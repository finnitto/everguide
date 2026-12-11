from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Branch, OvertureCandidate, OvertureImportRun, Provider, SourceObservation
from app.candidate_quality import classify_service
from app.overture_approval import assess_overture_candidate
from app import overture_feed, overture_tasks
from app.pricing_enrichment import _set_candidate_pricing_status
from fastapi import HTTPException
import pytest


def test_release_scan_does_not_modify_existing_candidate(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(overture_tasks, "SessionLocal", factory)
    monkeypatch.setattr(overture_tasks.settings, "overture_auto_process", False)
    with factory() as db:
        prior = OvertureCandidate(gers_id="existing", candidate_name="Original Funeral Directors",
                                  postcode="SS6 7AA", source_release="old", raw_data={"retained": True},
                                  status="exception_review", outcome="exception_review")
        run = OvertureImportRun(status="queued", outcomes={"_meta": {"ingestion_method": "scheduled_parquet"}})
        db.add_all([prior, run]); db.commit(); run_id = run.id
    result = overture_tasks.import_overture_records.run(run_id, [
        {"gers_id": "existing", "name": "Changed Funeral Directors", "postcode": "SS6 8BB", "taxonomy_primary": "funeral_service"},
        {"gers_id": "new", "name": "New Funeral Directors", "postcode": "SS6 7AA", "taxonomy_primary": "funeral_service"},
        {"gers_id": "florist", "name": "Fresh Flowers", "taxonomy_primary": "florist"},
        {"gers_id": "pet", "name": "Pet Cremation", "taxonomy_primary": "pet_cremation_service"},
    ], "2026-11-18.0")
    assert result["skipped_existing"] == 1
    replay = overture_tasks.import_overture_records.run(run_id, [
        {"gers_id": "new", "name": "New Funeral Directors", "postcode": "SS6 7AA", "taxonomy_primary": "funeral_service"},
    ], "2026-11-18.0")
    assert replay["imported"] == 0 and replay["skipped_existing"] == 1
    with factory() as db:
        old = db.query(OvertureCandidate).filter_by(gers_id="existing").one()
        assert (old.candidate_name, old.postcode, old.source_release, old.raw_data, old.outcome) == (
            "Original Funeral Directors", "SS6 7AA", "old", {"retained": True}, "exception_review")
        assert db.query(OvertureCandidate).filter_by(gers_id="new").count() == 1
        assert db.query(OvertureCandidate).filter_by(gers_id="florist").count() == 0
        assert db.query(OvertureCandidate).filter_by(gers_id="pet").count() == 0
        assert db.query(SourceObservation).count() == 1
    engine.dispose()


def test_explicit_repatriation_specialist_is_distinct_from_director():
    assert classify_service(name="Example Repatriation Specialists") == "repatriation_specialist"
    assert classify_service(name="Example Funeral Directors and Repatriation") == "funeral_director_candidate"
    assert assess_overture_candidate({"name": "Unclear service"})["outcome"] == "exception_review"
    assert classify_service(name="Northfleet Cemerty", taxonomy_primary="funeral_service") == "cemetery"


def test_generic_cemetery_name_needs_review():
    result = assess_overture_candidate({"name": "Cemetery", "taxonomy_primary": "cemetery",
        "postcode": "RM18 7QX", "address": "High Street", "town_city": "Tilbury",
        "sources_json": [{"license": "CDLA-Permissive-2.0"}]},
        geography_scope="england", point_in_england=True)
    assert result["outcome"] == "exception_review"
    assert "non_distinctive_service_name" in result["reasons"]


def test_unverified_overture_cemetery_is_hidden_in_new_only_mode(monkeypatch):
    from app.routers import providers
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(providers.settings, "new_listing_workflow_enabled", True)
    with factory() as db:
        provider = Provider(trading_name="Example Cemetery", provider_type="cemetery", status="published")
        branch = Branch(branch_name="Example Cemetery", address_line_1="High Street", town_city="Grays", postcode="RM17 5LS", status="published")
        provider.branches = [branch]; db.add(provider); db.flush()
        candidate = OvertureCandidate(gers_id="site", candidate_name=branch.branch_name, branch_id=branch.id,
            first_party_evidence={"identity_evidence_status": "unverified"})
        db.add(candidate); db.commit()
        query = db.query(Branch).join(Provider).filter(providers._human_service_filter())
        assert query.count() == 0
        candidate.first_party_evidence = {"identity_evidence_status": "matched"}; db.commit()
        assert query.count() == 1
        candidate.first_party_evidence = {"identity_evidence_status": "unverified", "independent_place_identity": {"status": "matched"}}; db.commit()
        assert query.count() == 1
    engine.dispose()


def test_cemetery_publication_requires_named_website_corroboration(monkeypatch):
    from app.routers import overture
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(overture.settings, "new_listing_workflow_enabled", True)
    with factory() as db:
        candidate = OvertureCandidate(gers_id="site", candidate_name="Example Cemetery", postcode="RM17 5LS",
            status="exception_review", outcome="exception_review",
            raw_data={"name": "Example Cemetery", "taxonomy_primary": "cemetery", "postcode": "RM17 5LS",
                      "address": "High Street", "town_city": "Grays", "geography_scope": "england",
                      "latitude": 51.48, "longitude": 0.33,
                      "sources_json": [{"license": "CDLA-Permissive-2.0"}]},
            assessment={"reasons": "overture_first_party_website_unavailable"},
            first_party_evidence={"point_in_scope": True, "identity_evidence_status": "unverified"})
        db.add(candidate); db.commit()
        result = overture._publication_decision(db, candidate, {"RM17 5LS": {"country": "England", "latitude": 51.48, "longitude": 0.33}})
        assert "place_identity_not_independently_confirmed" in result["reasons"]
        assert not result["eligible"]
    engine.dispose()


def test_registered_listing_same_name_and_postcode_is_held_across_categories():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        provider = Provider(trading_name="Example Funeral Directors", provider_type="repatriation", status="published")
        db.add(provider); db.flush()
        db.add(Branch(provider_id=provider.id, branch_name="Example Funeral Directors", address_line_1="1 High Street",
                      town_city="Rayleigh", postcode="SS6 7AA", status="published"))
        db.commit()
        conflict, parent = overture_tasks._existing_provider_match(db, {
            "name": "Example Funeral Directors", "postcode": "ss6 7aa", "taxonomy_primary": "funeral_service",
        })
        assert conflict is True and parent is None
        assert db.query(Provider).one().status == "published"
    engine.dispose()


def test_new_only_mode_does_not_attach_a_new_branch_to_existing_provider(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(overture_tasks.settings, "new_listing_workflow_enabled", True)
    with factory() as db:
        db.add(Provider(trading_name="Example Funeral Directors", provider_type="funeral_director",
                        website="https://example.test", status="published")); db.commit()
        conflict, parent = overture_tasks._existing_provider_match(db, {
            "name": "Example Funeral Directors", "postcode": "SS6 7AA",
            "website": "https://example.test", "taxonomy_primary": "funeral_service",
        })
        assert conflict is True and parent is None
    engine.dispose()


def test_distinct_brand_branch_requires_verified_postcode_in_website_path(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(overture_tasks.settings, "new_listing_workflow_enabled", True)
    with sessionmaker(bind=engine)() as db:
        provider = Provider(trading_name="Example Funeral Directors", provider_type="funeral_director",
                            website="https://example.test", status="published")
        db.add(provider); db.flush()
        db.add(Branch(provider_id=provider.id, branch_name="Example Funeral Directors", address_line_1="1 High Street",
                      town_city="Rayleigh", postcode="SS6 7AA", status="published")); db.commit()
        row = {"name": "Example Funeral Directors", "postcode": "RM17 5LS", "taxonomy_primary": "funeral_service",
               "website": "https://example.test/branches/RM17-5LS/"}
        assert overture_tasks._existing_provider_match(db, row) == (True, None)
        assert overture_tasks._existing_provider_match(db, row, verified_website=True) == (False, None)
        row["website"] = "https://example.test/branches/thurrock/"
        assert overture_tasks._existing_provider_match(db, row, verified_website=True) == (True, None)
        assert overture_tasks._existing_provider_match(db, row, verified_website=True, verified_location=True) == (False, None)
        assert overture_tasks._existing_provider_match(db, row, verified_website=False, verified_location=True) == (True, None)
        assert db.query(Provider).one().status == "published"
        assert db.query(Branch).one().postcode == "SS6 7AA"
    engine.dispose()


def test_cancelled_scan_is_not_resumed_on_task_redelivery():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        run = OvertureImportRun(status="cancelled", source_release="2026-11-18.0", celery_task_id="cancelled-task",
                                outcomes={"_meta": {"ingestion_method": "scheduled_parquet"}})
        db.add(run); db.commit()
        found, resumed = overture_feed._scheduled_run_for_task(db, "2026-11-18.0", "cancelled-task")
        assert found.id == run.id and found.status == "cancelled" and not resumed
    engine.dispose()


def test_operator_page_requires_exact_place_name_and_postcode(monkeypatch):
    raw = {'name': 'Stone Cemetery', 'postcode': 'DA9 9DX', 'website': 'https://council.example/'}
    base = {'status': 'reachable', 'robots_allowed': True, 'final_url': raw['website']}
    monkeypatch.setattr(overture_tasks, 'verify_candidate', lambda url: {**base, 'place_identity_evidence': [
        {'name': 'Cemetery', 'postcode': 'DA9 9DX'}, {'name': 'Stone Cemetery', 'postcode': 'DA1 1AA'}]})
    assert overture_tasks._verify_overture_supplied_sites(raw)[3] is False
    monkeypatch.setattr(overture_tasks, 'verify_candidate', lambda url: {**base, 'place_identity_evidence': [
        {'name': 'Stone Cemetery', 'postcode': 'DA9 9DX'}]})
    assert overture_tasks._verify_overture_supplied_sites(raw)[3] is True


def test_release_progress_counts_new_candidates_not_skipped_scan_rows(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(overture_tasks, "SessionLocal", factory)
    monkeypatch.setattr(overture_feed, "SessionLocal", factory)
    monkeypatch.setattr(overture_feed.settings, "overture_auto_process", False)
    monkeypatch.setattr(overture_feed.settings, "overture_feed_enabled", True)
    monkeypatch.setattr(overture_feed, "_get_latest_release", lambda: "2026-11-18.0")
    monkeypatch.setattr(overture_feed, "_get_ons_boundary", lambda scope: {})
    monkeypatch.setattr(overture_feed, "_inside_boundary", lambda *args: True)
    monkeypatch.setattr(overture_feed, "_query_latest_places", lambda release: iter([[
        {"gers_id": "known", "name": "Known Funeral Directors", "taxonomy_primary": "funeral_service"},
        {"gers_id": "new", "name": "New Funeral Directors", "taxonomy_primary": "funeral_service"},
        {"gers_id": "flowers", "name": "Fresh Flowers", "taxonomy_primary": "florist"},
    ]]))
    with factory() as db:
        db.add(OvertureCandidate(gers_id="known", candidate_name="Known Funeral Directors")); db.commit()
    result = overture_feed.poll_latest_overture_release.run()
    with factory() as db:
        run = db.get(OvertureImportRun, result["run_id"])
        assert run.records_received == 1
        assert run.records_imported == 1
        assert run.outcomes["_meta"]["england_records_seen"] == 3
        assert run.outcomes["_meta"]["skipped_existing"] == 1
        assert run.outcomes["_meta"]["run_type"] == "new_listing_scan"
    engine.dispose()


def test_prepare_action_requires_explicit_safe_local_configuration(monkeypatch):
    from app.routers import overture
    class Task:
        id = "test-task"
    monkeypatch.setattr(overture.poll_latest_overture_release, "delay", lambda: Task())
    monkeypatch.setattr(overture.settings, "new_listing_workflow_enabled", False)
    with pytest.raises(HTTPException) as error:
        overture.prepare_new_listings(reviewer="test")
    assert error.value.status_code == 409
    monkeypatch.setattr(overture.settings, "new_listing_workflow_enabled", True)
    monkeypatch.setattr(overture.settings, "overture_feed_enabled", True)
    monkeypatch.setattr(overture.settings, "overture_auto_process", True)
    monkeypatch.setattr(overture.settings, "price_enrichment_enabled", True)
    monkeypatch.setattr(overture.settings, "overture_related_services_enabled", True)
    with pytest.raises(HTTPException):
        overture.prepare_new_listings(reviewer="test")
    monkeypatch.setattr(overture.settings, "overture_related_services_enabled", False)
    monkeypatch.setattr(overture.settings, "overture_auto_publish", True)
    assert overture.prepare_new_listings(reviewer="test")["task_id"] == "test-task"


def test_new_scan_waits_for_price_checks_and_records_their_outcome():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        run = OvertureImportRun(status="price_enrichment", records_received=1, records_processed=1,
            outcomes={"_meta": {"run_type": "new_listing_scan", "pricing_enrichment_queued": 1}})
        db.add(run); db.flush()
        candidate = OvertureCandidate(gers_id="one", candidate_name="One", first_party_evidence={
            "pricing_enrichment": {"status": "queued", "overture_run_id": run.id}})
        db.add(candidate); db.commit()
        _set_candidate_pricing_status(db, candidate, "no_prices_found")
        db.commit(); db.refresh(run)
        assert run.status == "completed"
        assert run.outcomes["_meta"]["pricing_enrichment_terminal"] == 1
        assert run.outcomes["_meta"]["pricing_enrichment_outcomes"] == {"no_prices_found": 1}
    engine.dispose()


def test_pilot_is_bounded_and_does_not_suppress_full_release(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(overture_tasks, "SessionLocal", factory)
    monkeypatch.setattr(overture_feed, "SessionLocal", factory)
    monkeypatch.setattr(overture_feed.settings, "overture_auto_process", False)
    monkeypatch.setattr(overture_feed.settings, "overture_feed_enabled", True)
    monkeypatch.setattr(overture_feed, "_get_latest_release", lambda: "2026-11-18.0")
    monkeypatch.setattr(overture_feed, "_get_ons_boundary", lambda scope: {})
    monkeypatch.setattr(overture_feed, "_inside_boundary", lambda *args: True)
    seen_bounds = []
    def fake_query(release, bounds=None):
        seen_bounds.append(bounds)
        return iter([[{"gers_id": f"pilot-{i}", "name": f"Funeral Directors {i}",
                       "taxonomy_primary": "funeral_service"} for i in range(60)]]) if bounds else iter([])
    monkeypatch.setattr(overture_feed, "_query_latest_places", fake_query)
    pilot = overture_feed.poll_latest_overture_release.run(pilot=True)
    with factory() as db:
        run = db.get(OvertureImportRun, pilot["run_id"])
        assert run.records_imported == 50
        assert run.outcomes["_meta"]["run_type"] == "new_listing_pilot"
    full = overture_feed.poll_latest_overture_release.run()
    assert full["status"] == "imported" and full["run_id"] != pilot["run_id"]
    assert seen_bounds == [overture_feed.PILOT_BBOX, None]
    engine.dispose()


def test_only_website_unavailable_exception_may_reach_publication_checks():
    from app.routers.overture import _website_only_exception
    only_site = OvertureCandidate(gers_id="one", candidate_name="Place", outcome="exception_review",
        assessment={"reasons": "overture_first_party_website_unavailable"})
    assert _website_only_exception(only_site)
    only_site.assessment = {"reasons": "overture_first_party_website_unavailable;invalid_or_missing_uk_postcode"}
    assert not _website_only_exception(only_site)


def test_new_only_publication_checks_only_unchecked_completed_new_runs(monkeypatch):
    from types import SimpleNamespace
    from app.routers import overture
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(overture.settings, "new_listing_workflow_enabled", True)
    monkeypatch.setattr(overture.settings, "overture_auto_publish", True)
    monkeypatch.setattr(overture.publish_overture_drafts, "delay", lambda run_id: SimpleNamespace(id="task"))
    with factory() as db:
        complete = OvertureImportRun(status="completed", outcomes={"_meta": {"run_type": "new_listing_pilot"}})
        running = OvertureImportRun(status="processing", outcomes={"_meta": {"run_type": "new_listing_scan"}})
        old = OvertureImportRun(status="completed", outcomes={"_meta": {"run_type": "legacy"}})
        db.add_all([complete, running, old]); db.flush()
        def candidate(gers, run, outcome, reasons="", gate=None):
            return OvertureCandidate(gers_id=gers, candidate_name="Example Funeral Directors", status=outcome, outcome=outcome,
                raw_data={"name": "Example Funeral Directors", "taxonomy_primary": "funeral_service"},
                last_import_run_id=run.id, assessment={"reasons": reasons, "publication_gate": gate or {}})
        db.add_all([candidate("approved", complete, "enrichment_approved"),
            candidate("no-website", complete, "exception_review", "overture_first_party_website_unavailable"),
            candidate("missing-postcode", complete, "exception_review", "invalid_or_missing_uk_postcode"),
            candidate("already-checked", complete, "enrichment_approved", gate={"checked_at": "2026-01-01T00:00:00Z"}),
            candidate("held", complete, "enrichment_approved", gate={"status": "held", "checked_at": "2026-01-01T00:00:00Z"}),
            candidate("ongoing", running, "enrichment_approved"), candidate("old", old, "enrichment_approved")]); db.commit()
        execute = db.execute
        monkeypatch.setattr(db, "execute", lambda statement, *a, **kw: None if "pg_advisory_xact_lock" in str(statement) else execute(statement, *a, **kw))
        result = overture.start_publication_run(retry_held=True, reviewer="test", db=db)
        run = db.get(OvertureImportRun, result["run_id"])
        selected = {row.gers_id for row in db.query(OvertureCandidate).filter(
            OvertureCandidate.id.in_(run.outcomes["_meta"]["candidate_ids"])).all()}
        assert selected == {"approved", "no-website", "held"}
    engine.dispose()


def test_new_only_mode_rejects_unscoped_processing_without_changing_old_candidates(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(overture_tasks, "SessionLocal", factory)
    monkeypatch.setattr(overture_tasks.settings, "new_listing_workflow_enabled", True)
    with factory() as db:
        db.add(OvertureCandidate(gers_id="existing", candidate_name="Old", status="processing", outcome="exception_review"))
        db.commit()
    assert overture_tasks.process_overture_candidates.run()["status"] == "unscoped_processing_disabled"
    with factory() as db:
        assert db.query(OvertureCandidate).one().status == "processing"
    engine.dispose()
