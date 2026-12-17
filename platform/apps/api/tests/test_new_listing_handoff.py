import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import AuditEvent, Branch, OvertureCandidate, OvertureImportRun, PricingEvidence, Provider, ProviderAccessRequest, SourceObservation
from app.new_listing_handoff import PreparedListing, insert_prepared_draft, preview_destination
from app.routers.overture import NewListingPreviewPayload, preview_new_listing_handoff, receive_new_listing_draft
from app.handoff_preview_client import destination_endpoint, preview_batch, transfer_draft, _RejectRedirects


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close(); engine.dispose()


def record(**changes):
    return {"gers_id": "new-id", "name": "Example Funeral Directors", "postcode": "SS6 7AA",
            "taxonomy_primary": "funeral_service", **changes}


def prepared(**changes):
    return PreparedListing(record=record(address_line_1="1 High Street", town_city="Rayleigh", latitude=51.5, longitude=0.6,
        geography_scope="england", source="Overture Places", sources_json=[{"provider": "test", "license": "CDLA"}]),
        source_release="2026-11-18.0", first_party_evidence={"point_in_scope": True,
        "verification_status": "reachable", "robots_allowed": True, "website_url": "https://example.test",
        "enrichment_approval": {"status": "auto_approved", "provider_id": 999}}, **changes)


def test_existing_identity_is_skipped_without_changes(db):
    db.add(OvertureCandidate(gers_id="new-id", candidate_name="Original", raw_data={"keep": True})); db.commit()
    assert preview_destination(db, record())["status"] == "skip_existing_overture_id"
    assert db.query(OvertureCandidate).one().raw_data == {"keep": True}


def test_matching_registered_branch_is_held_across_categories(db):
    provider = Provider(trading_name="Example Funeral Directors", provider_type="repatriation", status="published")
    provider.branches = [Branch(branch_name="Example Funeral Directors", address_line_1="1 High Street",
                                town_city="Rayleigh", postcode="ss6 7aa", status="published")]
    db.add(provider); db.commit()
    result = preview_destination(db, record())
    assert result["status"] == "review" and "possible_existing_listing" in result["reasons"]
    assert db.query(Provider).one().status == "published"


def test_pending_registration_without_postcode_is_held(db):
    db.add(ProviderAccessRequest(service_category="funeral_director", business_name="Example Funeral Directors",
        contact_name="Example", contact_email="test@example.test", status="pending")); db.commit()
    assert "possible_pending_business_registration" in preview_destination(db, record())["reasons"]


def test_matching_nearby_branch_with_different_postcode_is_held(db):
    provider = Provider(trading_name="Example Funeral Directors", provider_type="funeral_director", status="published")
    provider.branches = [Branch(branch_name="Example Funeral Directors", address_line_1="1 High Street",
        town_city="Rayleigh", postcode="SS6 8BB", latitude=51.501, longitude=0.601, status="published")]
    db.add(provider); db.commit()
    result = preview_destination(db, record(latitude=51.5, longitude=0.6))
    assert "possible_existing_nearby_listing" in result["reasons"]


def test_unrelated_category_and_invalid_postcode_cannot_be_ready(db):
    result = preview_destination(db, record(name="Flowers", taxonomy_primary="florist", postcode=""))
    assert set(result["reasons"]) == {"category_not_confirmed_in_scope", "missing_or_invalid_identity_or_postcode"}


def test_preview_is_read_only_and_holds_duplicate_ids_in_request(db):
    payload = NewListingPreviewPayload(records=[record(), record()])
    result = preview_new_listing_handoff(payload, db=db)
    assert [row["status"] for row in result["items"]] == ["ready_for_further_checks", "review"]
    assert db.query(OvertureCandidate).count() == 0
    assert db.query(Provider).count() == 0


def test_handoff_endpoint_requires_reviewer_authentication():
    from app.main import app
    with TestClient(app) as client:
        response = client.post("/api/v1/overture/handoff/preview", json={"records": [record()]})
        transfer = client.post("/api/v1/overture/handoff/drafts", json=prepared().model_dump(mode="json"))
    assert response.status_code in {401, 403}
    assert transfer.status_code in {401, 403}


@pytest.mark.parametrize("bad", ["http://example.test", "https://a.test/path", "https://u:p@a.test", "https://a.test/?query=1"])
def test_client_rejects_unsafe_destination_origins(bad):
    with pytest.raises(ValueError):
        destination_endpoint(bad)


def test_client_sends_authenticated_preview_and_refuses_redirects():
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size): return b'{"items": []}'
    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "https://example.test/api/v1/overture/handoff/preview"
            assert request.get_header("Authorization") == "Bearer token"
            return Response()
    assert preview_batch("https://example.test", "token", [record()], opener=Opener()) == {"items": []}
    assert _RejectRedirects().redirect_request(None, None, 302, "", {}, "https://other.test") is None


def test_draft_transfer_is_idempotent_and_preserves_prices_as_pending(db):
    payload = prepared(prices=[{"service_category": "cremation", "service_name": "Simple funeral", "fee_type": "package",
        "amount": "1000", "source_name": "Price list", "source_url": "https://example.test/prices.pdf",
        "source_rights_basis": "Overture source", "source_retrieved_at": "2026-12-01T12:00:00Z", "evidence_sha256": "a" * 64}])
    result = insert_prepared_draft(db, payload, reviewer="test"); db.commit()
    assert result["status"] == "inserted_draft" and result["price_count"] == 1
    candidate = db.query(OvertureCandidate).one()
    assert candidate.outcome == "enrichment_approved"
    assert candidate.first_party_evidence["enrichment_approval"]["provider_id"] == candidate.provider_id
    assert db.query(Provider).one().status == "draft"
    assert db.query(Branch).one().status == "draft"
    assert db.query(PricingEvidence).one().review_status == "pending"
    assert db.query(SourceObservation).count() == 1
    assert db.query(AuditEvent).count() == 1
    assert insert_prepared_draft(db, payload, reviewer="test")["status"] == "skip_existing_overture_id"
    assert db.query(Provider).count() == db.query(PricingEvidence).count() == 1


def test_transfer_rechecks_destination_and_never_changes_matching_business(db):
    provider = Provider(trading_name="Example Funeral Directors", provider_type="funeral_director", status="published")
    provider.branches = [Branch(branch_name="Example Funeral Directors", address_line_1="1 High Street",
                                town_city="Rayleigh", postcode="SS6 7AA", status="published")]
    db.add(provider); db.commit()
    assert insert_prepared_draft(db, prepared(), reviewer="test")["status"] == "review"
    assert db.query(Provider).one().status == "published"
    assert db.query(OvertureCandidate).count() == 0


def test_transfer_holds_unverified_evidence_and_missing_approval(db):
    data = prepared().model_dump()
    data["first_party_evidence"]["robots_allowed"] = False
    assert insert_prepared_draft(db, PreparedListing(**data), reviewer="test")["status"] == "review"
    assert db.query(Provider).count() == 0


def test_transfer_rechecks_a_registration_added_after_preview(db):
    assert preview_destination(db, record())["status"] == "ready_for_further_checks"
    db.add(ProviderAccessRequest(service_category="funeral_director", business_name="Example Funeral Directors",
        contact_name="Example", contact_email="test@example.test", status="pending")); db.commit()
    assert insert_prepared_draft(db, prepared(), reviewer="test")["status"] == "review"
    assert db.query(Provider).count() == 0


def test_invalid_price_fails_before_creating_anything(db):
    payload = prepared(prices=[{"service_category": "cremation", "service_name": "Simple funeral", "fee_type": "package",
        "amount": "1000", "amount_upper": "500", "source_name": "Price list", "source_url": "https://example.test/prices.pdf",
        "source_rights_basis": "Overture source", "source_retrieved_at": "2026-12-01T12:00:00Z", "evidence_sha256": "a" * 64}])
    with pytest.raises(ValueError): insert_prepared_draft(db, payload, reviewer="test")
    assert db.query(Provider).count() == db.query(OvertureCandidate).count() == 0


def test_draft_endpoint_requires_explicit_enablement(db, monkeypatch):
    from app.config import settings
    from fastapi import HTTPException
    monkeypatch.setattr(settings, "new_listing_handoff_enabled", False)
    with pytest.raises(HTTPException) as error:
        receive_new_listing_draft(prepared(), reviewer="test", db=db)
    assert error.value.status_code == 409
    assert db.query(Provider).count() == 0


def test_transfer_client_requires_https_and_posts_to_drafts():
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size): return b'{"status":"inserted_draft"}'
    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "https://example.test/api/v1/overture/handoff/drafts"
            return Response()
    assert transfer_draft("https://example.test", "token", {}, opener=Opener())["status"] == "inserted_draft"
    with pytest.raises(ValueError): transfer_draft("http://example.test", "token", {})


def test_transfer_client_selects_completed_local_run(db, monkeypatch, capsys):
    from app import database, handoff_preview_client
    payload = prepared()
    run = OvertureImportRun(status="completed", outcomes={"_meta": {"run_type": "new_listing_scan"}})
    db.add(run); db.flush()
    candidate = OvertureCandidate(gers_id="new-id", candidate_name="Example Funeral Directors", postcode="SS6 7AA",
        source_release="2026-11-18.0", raw_data=payload.record, first_party_evidence=payload.first_party_evidence,
        outcome="enrichment_approved", last_import_run_id=run.id)
    db.add(candidate); db.commit()
    run_id = run.id
    seen = []
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.bind))
    monkeypatch.setattr(handoff_preview_client, "transfer_draft", lambda destination, token, prepared: seen.append(prepared) or {"status": "inserted_draft"})
    monkeypatch.setattr("sys.argv", ["handoff", "--run-id", str(run_id), "--transfer"])
    monkeypatch.setenv("WAYLANTA_DESTINATION_URL", "https://example.test")
    monkeypatch.setenv("WAYLANTA_REVIEWER_TOKEN", "token")
    handoff_preview_client.main()
    assert len(seen) == 1 and seen[0]["record"]["gers_id"] == "new-id"
    assert seen[0]["prices"] == []
    assert '"status": "draft_transfer"' in capsys.readouterr().out


def test_jsonl_replay_checks_manifest_and_writes_separate_reports(tmp_path, monkeypatch):
    from app import handoff_preview_client as client

    payload = prepared().model_dump(mode="json")
    monkeypatch.setattr(client, "load_run", lambda *args, **kwargs: ([payload], [], payload["source_release"]))
    export = tmp_path / "export"
    manifest = client.export_jsonl(export, 2, limit=1)
    assert manifest["record_count"] == 1

    submitted = set()

    def submit(destination, token, record):
        identity = record["record"]["gers_id"]
        if identity in submitted:
            return {"status": "skip_existing_overture_id"}
        submitted.add(identity)
        return {"status": "inserted_draft"}

    monkeypatch.setattr(client, "transfer_draft", submit)
    report = tmp_path / "first.jsonl"
    first = client.upload_jsonl(export, report, "https://example.test", "token")
    second = client.upload_jsonl(export, tmp_path / "second.jsonl", "https://example.test", "token")
    assert first["counts"] == {"inserted_draft": 1}
    assert second["counts"] == {"skip_existing_overture_id": 1}
    assert json.loads(report.read_text())["gers_id"] == payload["record"]["gers_id"]

    listings = export / "listings.jsonl"
    listings.write_bytes(listings.read_bytes().replace(b"}\n", b"} \n"))
    rejected = tmp_path / "rejected.jsonl"
    with pytest.raises(ValueError, match="checksum"):
        client.upload_jsonl(export, rejected, "https://example.test", "token")
    assert not rejected.exists()


def test_corrected_handoff_preserves_original_and_rechecks_effective_address(db):
    payload = prepared(approved_corrections={"revision": 1, "fields": {"address_line_1": {
        "value": "2 High Street", "original_value": "1 High Street", "source_url": "https://example.test/contact",
        "reason": "Operator address", "reviewer": "local-test-reviewer", "reviewed_at": "2026-12-15T12:00:00Z",
    }}})
    created = insert_prepared_draft(db, payload, reviewer="staging-reviewer")
    db.commit()
    candidate = db.get(OvertureCandidate, created["candidate_id"])
    assert candidate.raw_data["address_line_1"] == "1 High Street"
    assert candidate.approved_corrections["fields"]["address_line_1"]["reviewer"] == "local-test-reviewer"
    assert db.get(Branch, candidate.branch_id).address_line_1 == "2 High Street"
    assert insert_prepared_draft(db, payload, reviewer="staging-reviewer")["status"] == "skip_existing_overture_id"


def test_council_handoff_replay_retains_evidence_on_one_draft(db):
    from app.models import SourceObservation
    from app.routers import overture
    from app.new_listing_handoff import PreparedCouncilVenue, insert_council_draft

    source = {"url": "https://example.gov.uk/cemetery", "excerpt": "Cemetery on High Street", "sha256": "a" * 64}
    payload = PreparedCouncilVenue(kind="council_venue", venue={
        "name": "Example Cemetery", "authority": "example.gov.uk", "address_line_1": "High Street",
        "town_city": "Rayleigh", "postcode": "SS6 7AA", "latitude": 51.5, "longitude": 0.6,
        "point_source": "council_map_link", "services": {"cemetery": True},
        "location_source": source, "service_sources": {"cemetery": source},
    })
    created = insert_council_draft(db, payload, reviewer="staging-reviewer")
    db.commit()
    replay = insert_council_draft(db, payload, reviewer="staging-reviewer")
    assert replay == {"status": "skip_existing_council_venue", "branch_id": created["branch_id"]}
    assert db.query(Branch).one().status == "draft"
    assert db.query(SourceObservation).one().observed_data["venue"] == payload.venue
    assert overture.service_category_summary(db)["council_venues"]["totals"] == {"published": 0, "draft": 1}
    events = overture.list_overture_imports(db=db, include_activity=True)["items"]
    assert [(event["activity_type"], event["records_processed"]) for event in events] == [("council_handoff", 1)]
    second = payload.model_copy(update={"venue": {**payload.venue, "name": "Second Cemetery", "postcode": "CM1 1AA"}})
    insert_council_draft(db, second, reviewer="staging-reviewer")
    db.commit()
    events = overture.list_overture_imports(db=db, limit=1, include_activity=True)["items"]
    assert len(events) == 1
    assert events[0]["records_processed"] == 2
    assert events[0]["first_recorded_at"] < events[0]["created_at"]


def test_laptop_history_replay_preserves_completed_run_and_creates_no_jobs(db, monkeypatch, tmp_path):
    from app import handoff_preview_client as client
    from app.handoff_run_history import LaptopRun
    from app.routers import overture

    laptop_run = LaptopRun(
        source_id="251c54e1-65bd-48d3-a50d-a57ff4334900", run_id=3,
        ingestion_method="automatic_publication", started_at="2026-12-15T17:50:00Z",
        completed_at="2026-12-15T18:17:00Z", checked=6203, total=6203, published=4113, held=2090,
    )
    monkeypatch.setattr("app.handoff_run_history.load_laptop_runs", lambda *_: [laptop_run])
    export = tmp_path / "history"
    client.export_jsonl(export, None, history_run_ids=[3], source_id=laptop_run.source_id, history_only=True)
    monkeypatch.setattr(client, "transfer_run_history", lambda _, __, runs:
                        overture.receive_laptop_run_history([LaptopRun.model_validate(row) for row in runs], "reviewer", db))
    first = client.upload_jsonl(export, tmp_path / "first.jsonl", "https://example.test", "token")
    second = client.upload_jsonl(export, tmp_path / "second.jsonl", "https://example.test", "token")
    assert first["counts"] == second["counts"] == {}
    assert first["run_history"] == {"imported": 1, "already_present": 0}
    assert second["run_history"] == {"imported": 0, "already_present": 1}
    assert overture.list_overture_imports(db=db, include_activity=True)["items"] == []
    row, = overture.list_overture_imports(db=db, history_source="laptop")["items"]
    assert row["laptop_run_id"] == 3 and row["started_at"] == laptop_run.started_at
    assert row["completed_at"] == laptop_run.completed_at and row["records_processed"] == 6203
    assert (row["outcomes"]["published"], row["outcomes"]["held"]) == (4113, 2090)
    assert overture.list_overture_imports(db=db)["items"] == []
    assert db.query(Branch).count() == 0


def test_verified_council_jsonl_publication_is_atomic_and_replay_safe(db, monkeypatch, tmp_path):
    from fastapi import HTTPException
    from app import handoff_preview_client as client
    from app.config import settings
    from app.new_listing_handoff import PreparedCouncilVenue
    from app.routers import overture

    monkeypatch.setattr(settings, "new_listing_handoff_enabled", True)
    monkeypatch.setattr(settings, "overture_auto_publish", False)
    source = {"url": "https://example.gov.uk/cemetery", "excerpt": "Cemetery on High Street", "sha256": "a" * 64}
    record = {"kind": "council_venue", "venue": {
        "name": "Example Cemetery", "authority": "example.gov.uk", "address_line_1": "High Street",
        "town_city": "Rayleigh", "postcode": "SS6 7AA", "latitude": 51.5, "longitude": 0.6,
        "point_source": "council_map_link", "services": {"cemetery": True},
        "location_source": source, "service_sources": {"cemetery": source},
    }}
    monkeypatch.setattr(client, "load_council_venues", lambda _: [record])
    monkeypatch.setattr(client, "transfer_draft", lambda _, __, payload, *, publish_council:
                        overture.receive_new_listing_draft(PreparedCouncilVenue.model_validate(payload), "reviewer", db,
                                                          publish_council=publish_council))
    export = tmp_path / "verified"
    client.export_jsonl(export, None)
    first = client.upload_jsonl(export, tmp_path / "first.jsonl", "https://example.test", "token", publish_council=True)
    second = client.upload_jsonl(export, tmp_path / "second.jsonl", "https://example.test", "token", publish_council=True)
    assert first["counts"] == {"published": 1}
    assert second["counts"] == {"skip_existing_council_venue": 1}
    assert db.query(Branch).one().status == "published"
    blocked = {**record["venue"], "name": "Another Cemetery", "authority": "other.gov.uk"}
    result = overture.receive_new_listing_draft(PreparedCouncilVenue(kind="council_venue", venue=blocked),
                                                "reviewer", db, publish_council=True)
    assert result["status"] == "review"
    assert db.query(Branch).count() == 1
    with pytest.raises(HTTPException, match="Only verified council venues"):
        overture.receive_new_listing_draft(prepared(), "reviewer", db, publish_council=True)


def test_laptop_publication_evidence_can_transfer_a_website_free_funeral_director_as_draft(db):
    data = prepared().model_dump()
    data["record"]["sources_json"][0]["license"] = "CDLA-Permissive-2.0"
    data["first_party_evidence"] = {"point_in_scope": True}
    assert insert_prepared_draft(db, PreparedListing.model_validate(data), reviewer="reviewer")["status"] == "review"
    data["laptop_publication"] = {"run_id": 3, "checked_at": "2026-12-15T18:17:00Z"}
    data["first_party_evidence"]["conflicting_identity_or_branch_evidence"] = True
    assert insert_prepared_draft(db, PreparedListing.model_validate(data), reviewer="reviewer")["status"] == "review"
    del data["first_party_evidence"]["conflicting_identity_or_branch_evidence"]
    result = insert_prepared_draft(db, PreparedListing.model_validate(data), reviewer="reviewer")
    db.commit()
    assert result["status"] == "inserted_draft"
    candidate = db.get(OvertureCandidate, result["candidate_id"])
    branch = db.get(Branch, candidate.branch_id)
    assert branch.status == "draft" and branch.website is None
    assert candidate.first_party_evidence["laptop_publication"]["run_id"] == 3
    assert "enrichment_approval" not in candidate.first_party_evidence
    from app.overture_tasks import _existing_provider_match, _normalised_assessment_row

    row = _normalised_assessment_row(candidate.raw_data)
    assert _existing_provider_match(db, row, candidate=candidate) == (False, None)
    other = Provider(trading_name=branch.branch_name, provider_type="funeral_director", status="published")
    db.add(other)
    db.commit()
    assert _existing_provider_match(db, row, candidate=candidate) == (True, None)


def test_handoff_publication_checks_exact_allowlist_and_is_idempotent(db, monkeypatch):
    from app.config import settings
    from app.routers import overture

    monkeypatch.setattr(settings, "new_listing_handoff_enabled", True)
    monkeypatch.setattr(settings, "overture_auto_publish", False)
    data = prepared().model_dump()
    data["record"]["sources_json"][0]["license"] = "CDLA-Permissive-2.0"
    data["record"]["website"] = "https://example.test"
    first_id = insert_prepared_draft(db, PreparedListing.model_validate(data), reviewer="reviewer")["candidate_id"]
    data["record"].update(gers_id="other-id", name="Different Funeral Directors")
    second_id = insert_prepared_draft(db, PreparedListing.model_validate(data), reviewer="reviewer")["candidate_id"]
    db.commit()
    payload = overture.HandoffPublicationRun(operation_id="eb36556e-b477-429d-9c97-5bd8140539dd",
        targets=[{"id": first_id, "gers_id": "new-id"}])
    run = overture.start_handoff_publication(payload, "reviewer", db)
    assert overture.start_handoff_publication(payload, "reviewer", db)["id"] == run["id"]
    batch = overture.HandoffPublicationBatch(offset=0, postcodes={"SS6 7AA": {
        "country": "England", "latitude": 51.5, "longitude": 0.6,
    }})
    result = overture.apply_handoff_publication(run["id"], batch, db)
    assert result["items"][0]["status"] == "published", result["items"]
    assert result["status"] == "completed" and result["outcomes"]["published"] == 1
    assert overture.apply_handoff_publication(run["id"], batch, db)["items"] == []
    assert db.get(OvertureCandidate, second_id).outcome == "enrichment_approved"


def test_verified_overture_jsonl_publishes_and_retains_matched_price_approvals(db, monkeypatch, tmp_path):
    from app import handoff_preview_client as client
    from app.config import settings
    from app.pricing_enrichment import OVERTURE_VERIFIED_PERMISSION_BASIS
    from app.routers import overture, providers

    monkeypatch.setattr(settings, "new_listing_handoff_enabled", True)
    monkeypatch.setattr(settings, "overture_auto_publish", False)
    data = prepared().model_dump()
    data["record"]["website"] = "https://example.test"
    data["record"]["sources_json"][0]["license"] = "CDLA-Permissive-2.0"
    data["laptop_publication"] = {"run_id": 3, "checked_at": "2026-12-15T18:17:00Z"}
    price = {"service_category": "unattended_funeral", "service_name": "Unattended funeral",
             "fee_type": "package", "amount": "1200", "amount_upper": "1500", "includes": ["Transport"],
             "source_name": "Provider price list", "source_url": "https://example.test/prices",
             "source_rights_basis": "First party", "source_retrieved_at": "2026-12-15T12:00:00Z",
             "evidence_sha256": "a" * 64, "evidence_excerpt": "Unattended funeral from £1200",
             "evidence_payload": {"provenance": {"extraction_method": "deterministic_rules"}},
             "permission": {"source_url": "https://example.test", "source_domain": "example.test",
                             "permission_basis": OVERTURE_VERIFIED_PERMISSION_BASIS,
                             "approved_by": "system:overture_verified_website"},
             "approval": {"status": "approved", "reviewed_by": "laptop-reviewer",
                          "reviewed_at": "2026-12-15T16:00:00Z"}}
    invalid_price = {**price, "service_name": "Different source", "source_url": "https://unmatched.test/prices"}
    data["prices"] = [price, invalid_price]
    data = PreparedListing.model_validate(data).model_dump(mode="json")
    monkeypatch.setattr(client, "load_run", lambda *_, **__: ([data], [], data["source_release"]))
    monkeypatch.setattr("app.overture_publication.lookup_postcodes", lambda *_, **__: {
        "SS6 7AA": {"country": "England", "latitude": 51.5, "longitude": 0.6},
    })
    monkeypatch.setattr(client, "transfer_draft", lambda _, __, payload, *, publish_overture:
                        overture.receive_new_listing_draft(PreparedListing.model_validate(payload), "reviewer", db,
                                                          publish_overture=publish_overture))
    export = tmp_path / "one-step"
    client.export_jsonl(export, 2, include_laptop_published=True, publish_verified_overture=True)
    first = client.upload_jsonl(export, tmp_path / "first.jsonl", "https://example.test", "token")
    replay = client.upload_jsonl(export, tmp_path / "replay.jsonl", "https://example.test", "token")
    assert first["counts"] == {"published": 1}
    assert replay["counts"] == {"skip_existing_overture_id": 1}
    branch = db.query(Branch).one()
    assert branch.status == "published"
    rows = db.query(PricingEvidence).order_by(PricingEvidence.id).all()
    assert [row.review_status for row in rows] == ["approved", "pending"]
    assert rows[0].source_permission_id and rows[0].amount_upper == 1500
    assert rows[0].includes == ["Transport"] and rows[0].reviewed_by == "laptop-reviewer"
    assert rows[1].source_permission_id is None
    assert [row["service_name"] for row in providers._public_price_rows(db, branch.provider, branch)] == ["Unattended funeral"]


def test_backfill_approves_existing_price_without_creating_duplicate(db, monkeypatch):
    from app.config import settings
    from app.overture_publication import publish_eligible_draft
    from app.pricing_enrichment import OVERTURE_VERIFIED_PERMISSION_BASIS
    from app.routers import overture, providers

    monkeypatch.setattr(settings, "new_listing_handoff_enabled", True)
    price = {"service_category": "unattended_funeral", "service_name": "Unattended funeral",
             "fee_type": "package", "amount": "1200", "amount_upper": "1500", "includes": ["Transport"],
             "source_name": "Price list", "source_url": "https://example.test/prices",
             "source_rights_basis": "First party", "source_retrieved_at": "2026-12-15T12:00:00Z",
             "evidence_sha256": "a" * 64, "evidence_excerpt": "Unattended funeral from £1200"}
    data = prepared().model_dump()
    data["prices"] = [price]
    payload = PreparedListing.model_validate(data)
    result = insert_prepared_draft(db, payload, reviewer="transfer-reviewer")
    candidate = db.get(OvertureCandidate, result["candidate_id"])
    branch = db.get(Branch, candidate.branch_id)
    assert publish_eligible_draft(db, candidate, branch.provider, branch, [], enabled=True)
    db.commit()
    original = db.query(PricingEvidence).one()
    assert original.review_status == "pending"
    row = {**price, "permission": {"source_url": "https://example.test", "source_domain": "example.test",
                                    "permission_basis": OVERTURE_VERIFIED_PERMISSION_BASIS,
                                    "approved_by": "system:overture_verified_website"},
           "approval": {"status": "auto_approved", "reviewed_by": "laptop",
                        "reviewed_at": "2026-12-15T13:00:00Z"}}
    mismatch = {**row, "source_url": "https://other.test/prices"}
    batch = overture.ApprovedPriceHandoff(candidate_id=candidate.id, gers_id=candidate.gers_id,
        source_release=candidate.source_release, prices=[row, mismatch])
    first = overture.receive_approved_price_handoff(batch, "transfer-reviewer", db)
    second = overture.receive_approved_price_handoff(batch, "transfer-reviewer", db)
    assert first["counts"] == {"approved_existing": 1, "permission_held": 1}
    assert second["counts"] == {"already_approved": 1, "permission_held": 1}
    assert db.query(PricingEvidence).one().id == original.id
    visible, = providers._public_price_rows(db, branch.provider, branch)
    assert visible["verification_status"] == "automatically_checked"
    assert visible["includes"] == ["Transport"] and visible["amount_upper"] == "1500.00"


def test_render_jobs_launch_only_registered_workflow_tasks_and_track_completion(db, monkeypatch):
    from pydantic import SecretStr
    from app import render_directory_jobs as jobs
    from app.config import settings
    from app.models import OvertureImportRun

    monkeypatch.setattr(settings, "render_workflow_run_key", SecretStr("test-secret"))
    monkeypatch.setattr(settings, "render_workflow_slug", "waylanta-test")
    requests = []
    def render_request(payload):
        requests.append(payload)
        return {"id": "trn-test"}
    monkeypatch.setattr(jobs, "_render_request", render_request)
    result = jobs.start_render_job(db, jobs.RenderJobInput(job="prices"), "reviewer")
    assert result["status"] == "queued"
    assert requests == [{
        "task": "waylanta-test/directory_small",
        "input": [result["run_id"]],
        "idempotencyKey": f"directory-run-{result['run_id']}",
    }]
    with pytest.raises(Exception, match="already active"):
        jobs.start_render_job(db, jobs.RenderJobInput(job="pipeline"), "reviewer")

    class SessionContext:
        def __enter__(self):
            return db
        def __exit__(self, *args):
            pass

    monkeypatch.setattr(jobs, "SessionLocal", SessionContext)
    monkeypatch.setattr(jobs, "_run_step", lambda job, scope, run_id: {
        "checked": 5, "outcomes": {"completed": 5},
    } if (job, scope) == ("prices", "small") else pytest.fail("Unexpected job"))
    jobs.run_from_render(result["run_id"], "small", "trn-test")
    run = db.get(OvertureImportRun, result["run_id"])
    assert run.status == "completed" and run.started_at and run.completed_at
    assert run.records_processed == run.records_received == 5
    assert run.outcomes["steps"]["prices"]["outcomes"] == {"completed": 5}

def test_verified_branch_reattachment_preserves_public_branch_and_moves_draft_observation(db):
    from app.overture_linked_drafts import attach_private_branch, reattachment_plan

    result = insert_prepared_draft(db, prepared(), reviewer="reviewer")
    candidate = db.get(OvertureCandidate, result["candidate_id"])
    draft = db.get(Branch, candidate.branch_id)
    original = draft.provider
    parent = Provider(trading_name=original.trading_name, website=original.website,
                      provider_type="funeral_director", status="published")
    public = Branch(branch_name="Existing branch", address_line_1="2 Second Street",
                    town_city="Rayleigh", postcode="SS6 8AA", status="published")
    parent.branches.append(public)
    db.add(parent)
    db.flush()
    proof = {"source_url": "https://example.test/our-branches/rayleigh", "content_sha256": "a" * 64}
    target, reason = reattachment_plan(db, candidate, original, draft, proof)
    assert target == parent and reason is None
    assert draft.provider == original
    attach_private_branch(db, candidate, original, draft, parent, proof)
    assert draft.provider_id == candidate.provider_id == parent.id
    assert db.get(SourceObservation, candidate.source_observation_id).provider_id == parent.id
    assert public.provider_id == parent.id and public.status == "published"
    assert draft.status == original.status == "draft"
    assert db.query(AuditEvent).filter_by(action="verified_draft_branch_reattached").count() == 1


def test_verified_branch_reattachment_holds_same_postcode_and_provider_dependencies(db):
    from app.models import SourcePermission
    from app.overture_linked_drafts import reattachment_plan

    result = insert_prepared_draft(db, prepared(), reviewer="reviewer")
    candidate = db.get(OvertureCandidate, result["candidate_id"])
    draft = db.get(Branch, candidate.branch_id)
    original = draft.provider
    parent = Provider(trading_name=original.trading_name, website=original.website,
                      provider_type="funeral_director", status="published")
    existing = Branch(branch_name="Existing branch", address_line_1="2 Second Street",
                      town_city="Rayleigh", postcode=draft.postcode, status="published")
    parent.branches.append(existing)
    db.add(parent)
    db.flush()
    proof = {"source_url": "https://example.test/our-branches/rayleigh", "content_sha256": "a" * 64}
    assert reattachment_plan(db, candidate, original, draft, proof) == (None, "verified_branch_location_conflict")
    existing.postcode = "SS6 8AA"
    db.add(SourcePermission(provider_id=original.id, source_url="https://example.test", source_domain="example.test",
                            permission_basis="provider consent", permission_status="approved"))
    assert reattachment_plan(db, candidate, original, draft, proof) == (None, "draft_branch_has_provider_scoped_dependencies")
