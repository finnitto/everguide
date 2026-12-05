"""Read/write integration check that always rolls back the outer transaction."""
from sqlalchemy.orm import sessionmaker
from app.database import engine
from app.models import OvertureCandidate, OvertureImportRun, Provider, Branch
from app import overture_tasks, overture_publication

connection = engine.connect()
outer = connection.begin()
factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
try:
    session = factory()
    candidate = session.get(OvertureCandidate, 6937)
    assert candidate and candidate.outcome == "enrichment_approved"
    provider = session.get(Provider, candidate.provider_id)
    branch = session.get(Branch, candidate.branch_id)
    assert provider.status == branch.status == "draft"
    run = OvertureImportRun(status="queued", records_received=1, records_processed=0,
        outcomes={"_meta": {"run_type": "publication", "candidate_ids": [candidate.id]}})
    session.add(run)
    session.commit()
    run_id = run.id
    session.close()
    overture_tasks.SessionLocal = factory
    overture_tasks.settings.overture_auto_publish = True
    overture_publication.lookup_postcodes = lambda postcodes, **kwargs: {"RM17 5LS": {"country": "England", "latitude": 51.48623748, "longitude": 0.32462973}}
    result = overture_tasks.publish_overture_drafts.run(run_id)
    session = factory()
    session.expire_all()
    run = session.get(OvertureImportRun, run_id)
    candidate = session.get(OvertureCandidate, 6937)
    assert result["status"] == "completed" and run.records_processed == 1
    assert run.outcomes["published"] == 1 and candidate.outcome == "auto_approved_published"
    assert session.get(Branch, candidate.branch_id).status == "published"
    print("Publication worker integration passed inside rollback-only transaction")
    session.close()
finally:
    outer.rollback()
    connection.close()
