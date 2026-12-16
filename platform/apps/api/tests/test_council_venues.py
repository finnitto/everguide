import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import council_venues, overture_tasks
from app.database import Base
from app.models import AuditEvent, Branch, OvertureCandidate, OvertureImportRun, Provider, SourceObservation
from app.routers import council_venues as council_routes, overture, providers

SOURCE = "https://borough.gov.uk/burial"
LOCATION = "Riverside Cemetery and Crematorium, 12 Mill Lane, Southtown, AB12 3CD"
BURIAL = "New graves are available at Riverside Cemetery"
CREMATION = "Cremations can be booked at Riverside Crematorium"


def _payload():
    return council_venues.CouncilVenueInput(
        name="Riverside Cemetery and Crematorium", address_line_1="12 Mill Lane", town_city="Southtown",
        postcode="AB12 3CD", location_url=SOURCE, location_excerpt=LOCATION,
        services=[
            dict(category="cemetery", url=SOURCE, excerpt=BURIAL),
            dict(category="crematorium", url=SOURCE, excerpt=CREMATION),
        ],
    )


def _verify(payload, *, body=f"{LOCATION} {BURIAL} {CREMATION}", **extra):
    return council_venues.verify_council_venue(
        payload, verifier=lambda url, **_: {
            "status": "reachable", "robots_allowed": True, "final_url": url, "content_sha256": "digest",
            "council_text": body, "page_title": "Riverside Cemetery and Crematorium", **extra,
        },
        postcode_lookup=lambda _: {"AB12 3CD": {"country": "England", "latitude": 51.5, "longitude": -0.1}},
    )


def test_council_publication_ignores_overture_and_shows_each_evidenced_service(monkeypatch):
    monkeypatch.setattr(council_routes, "verify_council_venue", _verify)
    monkeypatch.setattr(providers.settings, "new_listing_workflow_enabled", True)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        candidate = OvertureCandidate(gers_id="old-pin", candidate_name="Riverside Cemetery",
            postcode="", outcome="exception_review", status="exception_review",
            raw_data={"latitude": 54.5, "longitude": -0.1})
        db.add(candidate)
        db.commit()
        payload = _payload()
        preview = council_routes.preview_council_venue(payload, "reviewer", db)
        assert preview["action"] == "create"
        assert db.query(Branch).count() == 0
        request = council_routes.CouncilVenuePublish(**payload.model_dump(), preview_fingerprint=preview["preview_fingerprint"])
        result = council_routes.publish_council_venue(request, "reviewer", db)
        assert council_routes.publish_council_venue(request, "reviewer", db)["status"] == "already_published"
        assert db.query(Provider).count() == db.query(Branch).count() == db.query(SourceObservation).count() == 1
        assert db.query(AuditEvent).count() == 1
        assert candidate.outcome == "exception_review" and candidate.branch_id is None and candidate.raw_data["latitude"] == 54.5
        counts = {item["id"]: item["published_count"] for item in providers.public_service_categories(db)["items"]}
        assert counts["cemetery"] == counts["crematorium"] == 1
        assert counts["woodland_burial"] == 0
        db.add(OvertureImportRun(status="completed", outcomes={
            "_meta": {"run_type": "council_venue_publication"},
            "authorities": {"first": {"reachable": 2, "inventory_venues": 4, "venue_statuses": ["published"]},
                            "second": {"reachable": 1, "inventory_venues": 1, "venue_statuses": ["held"]}},
        }))
        db.commit()
        admin = overture.service_category_summary(db)
        assert admin["council_venues"]["totals"] == {"published": 1, "draft": 0}
        assert {row["category"]: row["published"] for row in admin["council_venues"]["items"]} == {
            "cemetery": 1, "crematorium": 1, "woodland_burial": 0,
        }
        history = overture.list_overture_imports(db=db, include_activity=True)["items"]
        event = next(row for row in history if row.get("activity_type") == "council_publication_event")
        assert event["records_processed"] == 1 and event["status"] == "recorded"
        assert event["created_at"] and "started_at" not in event
        assert len(overture.list_overture_imports(db=db)["items"]) == 1
        assert admin["public_cemeteries"]["total"] == counts["cemetery"]
        assert admin["public_cemeteries"]["by_source"] == {"Local authority": 1}
        assert admin["public_cemeteries"]["listings"][0]["id"] == result["branch_id"]
        assert admin["council_coverage"]["with_inventory"] == 2
        assert admin["council_coverage"]["with_verified_venues"] == 1
        public = providers.public_service(result["branch_id"], db)
        assert public["listing_provenance"]["listing_source"] == "Local authority"
        assert public["category_label"] == "Cemetery and crematorium"
        assert overture_tasks._existing_provider_match(db, {
            "name": "Riverside Crematorium", "postcode": "AB12 3CD",
            "latitude": 51.5, "longitude": -0.1,
        }) == (True, None)

        # A later confirmation of burial alone supersedes the earlier service
        # set on the same physical site.
        payload.services = payload.services[:1]
        new_preview = council_routes.preview_council_venue(payload, "reviewer", db)
        assert new_preview["action"] == "update"
        request = council_routes.CouncilVenuePublish(**payload.model_dump(), preview_fingerprint=new_preview["preview_fingerprint"])
        assert council_routes.publish_council_venue(request, "reviewer", db)["branch_id"] == result["branch_id"]
        counts = {item["id"]: item["published_count"] for item in providers.public_service_categories(db)["items"]}
        assert counts["cemetery"] == 1 and counts["crematorium"] == 0


def test_unverified_or_inactive_service_cannot_be_published():
    payload = _payload()
    inactive = "Riverside Crematorium is permanently closed for cremations"
    payload.services[1].excerpt = inactive
    with pytest.raises(ValueError, match="active crematorium"):
        _verify(payload, body=f"{LOCATION} {BURIAL} {inactive}")
    payload = _payload()
    payload.services[1].url = council_venues.HttpUrl("https://elsewhere.gov.uk/book")
    with pytest.raises(ValueError, match="same authority"):
        _verify(payload)


def test_venue_can_use_a_council_map_when_the_site_has_no_postcode(monkeypatch):
    monkeypatch.setattr(overture_tasks, "_get_ons_boundary", lambda _: {
        "type": "Polygon", "coordinates": [[[-1, 51], [0, 51], [0, 52], [-1, 52], [-1, 51]]],
    })
    payload = _payload()
    payload.postcode = ""
    payload.location_excerpt = "Riverside Cemetery and Crematorium, 12 Mill Lane, Southtown"
    payload.map_url = council_venues.HttpUrl("https://www.google.co.uk/maps/place/Riverside+Cemetery/@51.5,-0.1,17z")
    with pytest.raises(ValueError, match="not found"):
        _verify(payload)
    result = _verify(payload, council_map_links=[str(payload.map_url)])
    assert (result["point_source"], result["postcode"], result["latitude"], result["longitude"]) == (
        "council_map_link", "", 51.5, -0.1,
    )


def test_preview_cannot_publish_after_another_branch_creates_a_conflict(monkeypatch):
    monkeypatch.setattr(council_routes, "verify_council_venue", _verify)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        payload = _payload()
        preview = council_routes.preview_council_venue(payload, "reviewer", db)
        provider = Provider(trading_name="Riverside Crematorium", provider_type="crematorium")
        provider.branches = [Branch(branch_name="Riverside Crematorium", address_line_1="12 Mill Lane",
                                    town_city="Southtown", postcode="AB12 3CD")]
        db.add(provider)
        db.commit()
        request = council_routes.CouncilVenuePublish(**payload.model_dump(), preview_fingerprint=preview["preview_fingerprint"])
        with pytest.raises(HTTPException) as status:
            council_routes.publish_council_venue(request, "reviewer", db)
        assert status.value.status_code == 409
        assert db.query(Branch).count() == 1 and db.query(SourceObservation).count() == 0


def test_automatic_council_publication_keeps_competing_overture_drafts_private():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for i, name in enumerate(("Riverside Cemetery", "Riverside Crematorium")):
            provider = Provider(trading_name=name, provider_type=("cemetery", "crematorium")[i])
            branch = Branch(branch_name=name, address_line_1="12 Mill Lane", town_city="Southtown", postcode="AB12 3CD")
            provider.branches = [branch]
            db.add(provider)
            db.flush()
            db.add(OvertureCandidate(gers_id=f"draft-{i}", branch_id=branch.id, candidate_name=name,
                                     status="enrichment_approved", outcome="enrichment_approved"))
        db.commit()
        venue = _verify(_payload())
        result = council_routes.publish_verified_council_venue(db, venue, actor="system:council_publication")
        assert result["status"] == "published"
        assert db.query(Branch).filter_by(status="published").count() == 1
        assert db.query(Branch).filter_by(status="draft").count() == 2
        repeated = council_routes.publish_verified_council_venue(db, venue, actor="system:council_publication")
        assert repeated["status"] == "already_published" and repeated["branch_id"] == result["branch_id"]
        assert db.query(SourceObservation).count() == 1


def test_council_evidence_takes_over_the_existing_public_overture_branch():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        provider = Provider(trading_name="Riverside Crematorium", provider_type="crematorium", status="published")
        branch = Branch(branch_name="Riverside Crematorium", address_line_1="Old Gate", town_city="Southtown",
                        postcode="AB12 3CD", status="published")
        provider.branches = [branch]
        db.add(provider)
        db.flush()
        candidate = OvertureCandidate(gers_id="previously-published", branch_id=branch.id, candidate_name=branch.branch_name,
                                      status="auto_approved_published", outcome="auto_approved_published",
                                      raw_data={"address_line_1": "Old Gate"})
        db.add(candidate)
        db.commit()
        result = council_routes.publish_verified_council_venue(db, _verify(_payload()), actor="system:council_publication")
        assert db.query(Branch).count() == 1 and result["branch_id"] == branch.id
        assert branch.address_line_1 == "12 Mill Lane" and branch.website == SOURCE
        assert candidate.raw_data == {"address_line_1": "Old Gate"} and candidate.branch_id == branch.id
        assert providers.public_service(branch.id, db)["listing_provenance"]["listing_source"] == "Local authority"


def test_main_workflow_launches_council_lane_even_without_overture(monkeypatch):
    from types import SimpleNamespace
    from app import council_venue_tasks
    from app.routers import overture

    calls = []
    monkeypatch.setattr(overture.settings, "new_listing_workflow_enabled", True)
    monkeypatch.setattr(overture.settings, "council_venue_auto_publish", True)
    monkeypatch.setattr(overture.settings, "overture_feed_enabled", False)
    monkeypatch.setattr(council_venue_tasks.publish_council_sources, "delay",
                        lambda: calls.append("council") or SimpleNamespace(id="council-job"))
    monkeypatch.setattr(overture.poll_latest_overture_release, "delay", lambda: pytest.fail("Overture was disabled"))
    result = overture.prepare_new_listings(reviewer="workflow-operator")
    assert result["council_task_id"] == result["task_id"] == "council-job"
    assert calls == ["council"]

def test_official_gis_boundary_can_verify_named_address_without_postcode(monkeypatch):
    from app.council_gis import _features

    name = "Riverside Cemetery and Crematorium"
    geometry = {"type": "Polygon", "coordinates": [[
        [-0.11, 51.49], [-0.09, 51.49], [-0.09, 51.51], [-0.11, 51.51], [-0.11, 51.49],
    ]]}
    feature, = _features({"type": "FeatureCollection", "features": [
        {"properties": {"name": name}, "geometry": geometry},
    ]}, "https://borough.gov.uk/cemeteries.geojson", "dataset-digest")
    monkeypatch.setattr(overture_tasks, "_get_ons_boundary", lambda scope: geometry)
    payload = _payload()
    payload.postcode = ""
    payload.location_excerpt = f"{name}, 12 Mill Lane, Southtown"
    page = {
        "status": "reachable", "robots_allowed": True, "final_url": SOURCE, "content_sha256": "official",
        "council_text": f"{payload.location_excerpt} {BURIAL} {CREMATION}", "council_main_heading": name,
    }

    def refuse_postcode(_):
        pytest.fail("The boundary route looked up a postcode")

    venue = council_venues.verify_council_venue(
        payload, verifier=lambda *_, **__: page, postcode_lookup=refuse_postcode, gis_point=feature,
    )
    assert venue["postcode"] == ""
    assert venue["point_source"] == "council_gis_boundary"
    assert venue["gis_source"]["boundary_sha256"] == feature["boundary_sha256"]


def test_laptop_verified_publication_checks_exact_draft_and_possible_duplicate():
    from app.new_listing_handoff import PreparedCouncilVenue, insert_council_draft

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        venue = _verify(_payload())
        venue["location_source"]["sha256"] = "a" * 64
        for source in venue["service_sources"].values():
            source["sha256"] = "b" * 64
        payload = PreparedCouncilVenue(kind="council_venue", venue=venue)
        branch_id = insert_council_draft(db, payload, reviewer="reviewer")["branch_id"]
        db.commit()
        changed = payload.model_copy(update={"venue": {**venue, "latitude": 51.6}})
        with pytest.raises(HTTPException, match="coordinates"):
            council_routes.publish_laptop_verified_draft(branch_id, changed, "reviewer", db)
        db.rollback()
        duplicate = Provider(trading_name="Riverside Cemetery and Crematorium", provider_type="funeral_director")
        duplicate.branches.append(Branch(branch_name=duplicate.trading_name, address_line_1="12 Mill Lane", town_city="Southtown", postcode=venue["postcode"]))
        db.add(duplicate)
        db.commit()
        with pytest.raises(HTTPException, match="Possible duplicate branch"):
            council_routes.publish_laptop_verified_draft(branch_id, payload, "reviewer", db)
        db.rollback()
        db.delete(duplicate.branches[0])
        db.delete(duplicate)
        db.commit()
        result = council_routes.publish_laptop_verified_draft(branch_id, payload, "reviewer", db)
        assert result["status"] == "published" and result["branch_id"] == branch_id
        assert db.query(Branch).count() == 1
