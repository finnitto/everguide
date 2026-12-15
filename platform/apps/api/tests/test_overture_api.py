from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base, get_db
from app.identity_review_auth import require_identity_reviewer
from app.main import app


def test_reason_filters_apply_before_pagination_without_modifying_candidates():
    from app.models import OvertureCandidate
    from app.routers.overture import list_overture_candidates
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        db.add_all([
            OvertureCandidate(gers_id="1", candidate_name="Alpha", outcome="exception_review", assessment={"reasons": "invalid_or_missing_uk_postcode"}),
            OvertureCandidate(gers_id="2", candidate_name="Beta", outcome="exception_review", assessment={"reasons": "overture_first_party_website_unavailable"}),
            OvertureCandidate(gers_id="3", candidate_name="Gamma", outcome="exception_review", assessment={"publication_gate": {"status": "held", "reasons": ["invalid_or_missing_uk_postcode"]}}),
        ]); db.commit()
        included = list_overture_candidates(queue="review", reason="invalid_or_missing_uk_postcode", limit=1, db=db)
        excluded = list_overture_candidates(queue="review", reason="invalid_or_missing_uk_postcode", reason_mode="exclude", db=db)
        assert included["count"] == 2 and len(included["items"]) == 1
        assert excluded["count"] == 1 and excluded["items"][0]["candidate_name"] == "Beta"
        assert db.query(OvertureCandidate).count() == 3
    engine.dispose()


def test_review_queue_includes_publication_holds_and_supports_search_and_pagination():
    from app.models import OvertureCandidate
    from app.routers.overture import list_overture_candidates
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        db.add_all([
            OvertureCandidate(gers_id="g-1", candidate_name="Alpha", postcode="RM17 5LS", status="enrichment_approved", outcome="enrichment_approved", assessment={"publication_gate": {"status": "held", "reasons": ["postcode_coordinate_mismatch"]}}, raw_data={}),
            OvertureCandidate(gers_id="g-2", candidate_name="Beta", status="exception_review", outcome="exception_review", assessment={}, raw_data={}),
            OvertureCandidate(gers_id="g-3", candidate_name="Gamma", status="enrichment_approved", outcome="enrichment_approved", assessment={}, raw_data={}),
        ])
        db.commit()
        queue = list_overture_candidates(queue="review", db=db)
        assert queue["count"] == 2
        held = list_overture_candidates(queue="publication_held", q="mismatch", db=db)
        assert held["count"] == 1 and held["items"][0]["candidate_name"] == "Alpha"
        page = list_overture_candidates(queue="review", limit=1, offset=1, db=db)
        assert page["count"] == 2 and page["items"][0]["candidate_name"] == "Beta"
    finally:
        db.close()
        engine.dispose()


def test_manual_overture_import_endpoint_is_retired():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_identity_reviewer] = lambda: "test-reviewer"
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/overture/imports", json={
                "source_release": "2026-10-15",
                "records": [{"gers_id": "api-gers-1", "name": "API Funeral Directors"}],
            })
            assert response.status_code == 410, response.text
            assert "official Overture Places feed" in response.json()["detail"]

            db = factory()
            try:
                from app.models import OvertureImportRun, OvertureCandidate
                assert db.query(OvertureImportRun).count() == 0
                assert db.query(OvertureCandidate).count() == 0
            finally:
                db.close()
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_identity_reviewer, None)
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_overture_feed_check_endpoint_queues_latest_release_check(monkeypatch):
    from app.routers import overture as overture_router
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_identity_reviewer] = lambda: "test-reviewer"
    monkeypatch.setattr(overture_router.settings, "overture_feed_enabled", True)
    monkeypatch.setattr(overture_router.poll_latest_overture_release, "delay",
        lambda *a, **k: type("Task", (), {"id": "feed-check-task"})())
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/overture/feed/check")
            assert response.status_code == 202, response.text
            assert response.json()["task_id"] == "feed-check-task"
            status = client.get("/api/v1/overture/status").json()
            assert status["feed_enabled"] is True
            assert status["feed_schedule"].startswith("Daily at")
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_identity_reviewer, None)
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_manual_feed_check_remains_available_when_scheduling_is_disabled(monkeypatch):
    from app.routers import overture as overture_router
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_identity_reviewer] = lambda: "test-reviewer"
    monkeypatch.setattr(overture_router.settings, "overture_feed_enabled", True)
    monkeypatch.setattr(overture_router.settings, "overture_scheduled_tasks_enabled", False)
    monkeypatch.setattr(overture_router.poll_latest_overture_release, "delay",
        lambda *a, **k: type("Task", (), {"id": "manual-feed-check"})())
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/overture/feed/check")
            assert response.status_code == 202, response.text
            assert response.json()["task_id"] == "manual-feed-check"
            status = client.get("/api/v1/overture/status").json()
            assert status["feed_enabled"] is True
            assert status["scheduled_tasks_enabled"] is False
            assert status["feed_schedule_enabled"] is False
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_identity_reviewer, None)
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_candidate_csv_exports_filtered_results_beyond_current_page():
    import csv
    from io import StringIO
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.database import Base
    from app.models import OvertureCandidate
    from app.routers.overture import list_overture_candidates

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            OvertureCandidate(gers_id="first", candidate_name='=Cemetery "One"', postcode="", outcome="exception_review"),
            OvertureCandidate(gers_id="second", candidate_name="Cemetery Two", postcode="", outcome="exception_review"),
            OvertureCandidate(gers_id="other", candidate_name="Other Service", postcode="", outcome="exception_review"),
        ])
        db.commit()
        response = list_overture_candidates(queue="publication", q="Cemetery", limit=1, offset=1, db=db, export_csv=True)
    rows = list(csv.DictReader(StringIO(response.body.decode("utf-8-sig"))))
    assert [row["Name"] for row in rows] == ['\'=Cemetery "One"', "Cemetery Two"]
    assert [row["Listing status"] for row in rows] == ["Not published", "Not published"]
    assert response.headers["cache-control"] == "no-store"
