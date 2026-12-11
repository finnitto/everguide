from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi import HTTPException
import pytest
from app.database import Base
from app.models import AuditEvent, OvertureCandidate, OvertureImportRun, Provider, Branch
from app.routers.overture import CandidateArchivePayload, archive_candidates, list_overture_candidates, list_overture_imports, _enrichment_approval_availability


def test_review_archive_is_per_queue_reversible_and_audited():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        c = OvertureCandidate(gers_id='one', candidate_name='Example', outcome='exception_review', status='exception_review',
            assessment={'publication_gate': {'status': 'held'}}, first_party_evidence={})
        db.add(c); db.commit()
        assert list_overture_candidates(queue='enrichment', db=db)['count'] == 0
        assert list_overture_candidates(queue='publication', db=db)['count'] == 1
        archive_candidates(CandidateArchivePayload(candidate_ids=[c.id], queue='publication', action='archive', reason='Reviewed and noted'), reviewer='admin', db=db)
        assert list_overture_candidates(queue='enrichment', db=db)['count'] == 0
        assert list_overture_candidates(queue='publication', db=db)['count'] == 0
        archived = list_overture_candidates(queue='publication', archive_state='archived', db=db)
        assert archived['count'] == 1 and archived['items'][0]['archive']['reason'] == 'Reviewed and noted'
        archive_candidates(CandidateArchivePayload(candidate_ids=[c.id], queue='publication', action='unarchive', reason='Needs another look'), reviewer='admin', db=db)
        assert list_overture_candidates(queue='publication', db=db)['count'] == 1
        assert [a.detail['reason'] for a in db.query(AuditEvent).order_by(AuditEvent.id)] == ['Reviewed and noted', 'Needs another look']
        assert c.outcome == 'exception_review'
    engine.dispose()


def test_bulk_archive_is_atomic_and_published_price_exception_stays_in_enrichment_queue():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        provider = Provider(trading_name='Published', provider_type='funeral_director', status='published')
        branch = Branch(branch_name='Published', address_line_1='1 High Street', town_city='Grays', postcode='RM17 5LS', status='published')
        provider.branches = [branch]; db.add(provider); db.flush()
        c = OvertureCandidate(gers_id='published', candidate_name='Published', outcome='auto_approved_published', status='auto_approved_published',
            provider_id=provider.id, branch_id=branch.id, first_party_evidence={'pricing_enrichment': {'status': 'failed'}}, assessment={'publication_gate': {'status': 'held'}})
        db.add(c); db.commit()
        assert list_overture_candidates(queue='enrichment', db=db)['count'] == 1
        assert list_overture_candidates(queue='publication', db=db)['count'] == 0
        c.first_party_evidence = {'pricing_enrichment': {'status': 'review_required'}}; db.commit()
        assert list_overture_candidates(queue='enrichment', db=db)['count'] == 1
        with pytest.raises(HTTPException):
            archive_candidates(CandidateArchivePayload(candidate_ids=[c.id, 999], queue='enrichment', action='archive', reason='Reviewed'), reviewer='admin', db=db)
        assert list_overture_candidates(queue='enrichment', archive_state='archived', db=db)['count'] == 0
    engine.dispose()


def test_all_active_jobs_returned_even_when_older_than_recent_limit():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        db.add(OvertureImportRun(status='running', outcomes={})); db.flush()
        db.add_all([OvertureImportRun(status='completed', outcomes={}) for _ in range(25)]); db.commit()
        runs = list_overture_imports(limit=6, db=db)['items']
        assert len(runs) == 7 and runs[0]['status'] == 'running'
    engine.dispose()


def test_multiple_location_types_filter_before_count_and_pagination():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        for index, kind in enumerate(['cemetery', 'crematorium', 'funeral_director_candidate']):
            db.add(OvertureCandidate(gers_id=str(index), candidate_name=f'Place {index}', outcome='exception_review',
                status='exception_review', assessment={'service_class': kind}, raw_data={}))
        db.add(OvertureCandidate(gers_id='woodland', candidate_name='Example Woodland Burial Ground', outcome='exception_review',
            status='exception_review', assessment={'service_class': 'cemetery'}, raw_data={}))
        db.commit()
        result = list_overture_candidates(queue='publication', service_types='cemetery,crematorium', limit=1, db=db)
        assert result['count'] == 3 and len(result['items']) == 1
        assert list_overture_candidates(queue='publication', service_types='funeral_director_candidate', db=db)['count'] == 1
        assert list_overture_candidates(queue='publication', service_types='woodland_burial', db=db)['count'] == 1
        with pytest.raises(HTTPException):
            list_overture_candidates(queue='publication', service_types='unknown', db=db)
    engine.dispose()


def test_approval_explains_missing_source_and_branch_conflict():
    raw = {'name': 'Fenix Funeral', 'taxonomy_primary': 'funeral_home', 'website': 'https://fenix.example/branch',
           'postcode': 'RM17 5DA', 'address_line_1': '1 High Street', 'town_city': 'Grays'}
    c = OvertureCandidate(gers_id='f', candidate_name='Fenix Funeral', postcode='RM17 5DA', outcome='exception_review',
        raw_data=raw, assessment={'reasons': 'existing_provider_or_branch_conflict'},
        first_party_evidence={'website_url': raw['website'], 'verification_status': 'reachable', 'robots_allowed': True})
    assert 'conflict' in _enrichment_approval_availability(c)['reason']
    c.assessment = {'reasons': 'confidence_below_threshold'}
    assert _enrichment_approval_availability(c)['available']
    c.raw_data = {**raw, 'website': ''}
    assert 'website' in _enrichment_approval_availability(c)['reason']
