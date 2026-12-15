import io
import json
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Branch, PricingEvidence, Provider, OvertureCandidate
from app.routers import providers
from app.candidate_quality import classify_service
from app.identity_review_auth import require_identity_reviewer
from app.overture_classification_audit import classification_impact


def test_related_services_require_verified_registration_or_claim():
    from app.models import SourceObservation, BusinessAccount, BusinessListingAccess
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); db = sessionmaker(bind=engine)()
    branches = {}
    for name, kind in [("Unclaimed", "florist"), ("Registered", "florist"), ("Claimed", "florist"), ("Town Cemetery", "cemetery"), ("Woodland Burial Ground", "cemetery"), ("Example Repatriation", "repatriation")]:
        provider = Provider(trading_name=name, provider_type=kind, status="published")
        branch = Branch(branch_name=name, address_line_1="1 High Street", town_city="Grays", postcode="RM17 5LS", status="published"); provider.branches=[branch]
        db.add(provider); db.flush(); branches[name]=branch
    db.add(SourceObservation(branch_id=branches["Registered"].id,source_type="business_registration",source_name="Registration",review_status="accepted"))
    account=BusinessAccount(email="owner@example.com",password_hash="hash"); db.add(account);db.flush()
    db.add(BusinessListingAccess(account_id=account.id,branch_id=branches["Claimed"].id,granted_by="reviewer"));db.commit()
    names={b.branch_name for b in db.query(Branch).join(Provider).filter(providers._service_source_policy()).all()}
    assert names=={"Registered","Claimed","Town Cemetery","Woodland Burial Ground","Example Repatriation"}
    counts={item["id"]:item["published_count"] for item in providers.public_service_categories(db=db)["items"]}
    assert counts["florist"]==2 and counts["cemetery"]==2 and counts["woodland_burial"]==1 and counts["caterer"]==0
    assert counts["repatriation"] == 1
    db.close();engine.dispose()


def test_graveyards_and_funeral_director_insurance_are_not_directors():
    assert classify_service(name="Crossbones Graveyard & Garden of Remembrance", taxonomy_primary="funeral_service") == "cemetery"
    assert classify_service(name="Funeral Director Insurance", taxonomy_primary="insurance_agency") == "insurance_service"
    assert classify_service(name="FuneralExperts.com", taxonomy_primary="funeral_service") == "directory_or_comparison"
    assert classify_service(name="Sysoon Incorporated", taxonomy_primary="funeral_service") == "directory_or_comparison"
    assert classify_service(name="Smith Funeral Directors", taxonomy_primary="funeral_service") == "funeral_director_candidate"
    assert classify_service(name="Graveyard View Funeral Directors", taxonomy_primary="funeral_service") == "funeral_director_candidate"


def test_obvious_non_directors_are_hidden_before_pagination_and_from_profile():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        for name in ("Crossbones Graveyard & Garden of Remembrance", "Funeral Director Insurance", "FuneralExperts.com", "Sysoon Incorporated", "Graveyard View Funeral Directors", "Smith Funeral Directors"):
            provider = Provider(trading_name=name, provider_type="funeral_director", status="published")
            provider.branches = [Branch(branch_name=name, address_line_1="1 High Street", town_city="London", postcode="EC2V 5AA", status="published")]
            db.add(provider)
        db.commit()
        hidden_id = db.query(Branch).filter(Branch.branch_name.like("Crossbones%")).one().id
    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            result = client.get("/api/v1/directory/search", params={"q": "London", "limit": 1}).json()
            assert result["total"] == 2
            assert result["items"][0]["branch_name"] == "Graveyard View Funeral Directors"
            assert client.get(f"/api/v1/directory/branches/{hidden_id}").status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_location_review_requires_reviewer_and_displays_only_recorded_evidence():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        provider = Provider(trading_name="Example", provider_type="funeral_director", status="published")
        provider.branches = [Branch(branch_name="Example", address_line_1="1 High Street", town_city="London", postcode="EC2V 5AA", status="published")]
        db.add(provider); db.commit(); branch_id = provider.branches[0].id
    def override_db():
        db = factory()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            path = f"/api/v1/providers/branches/{branch_id}/location-review"
            payload = {"location_type": "head_office", "source_url": "https://example.org/contact", "evidence_excerpt": "Head office at this address", "review_notes": "Official contact page identifies the head office."}
            assert client.get(f"/api/v1/directory/branches/{branch_id}").json()["location_review"] is None
            assert client.post(path, json=payload).status_code == 401
            queue = "/api/v1/providers/branches/location-worklist"
            assert client.get(queue).status_code == 401
            app.dependency_overrides[require_identity_reviewer] = lambda: "reviewer"
            assert [item["id"] for item in client.get(queue).json()["items"]] == [branch_id]
            assert client.post(path, json=payload).status_code == 201
            assert client.get(queue).json()["items"] == []
            assert client.get(queue, params={"branch_id": branch_id}).json()["items"][0]["review"]["type"] == "head_office"
            detail = client.get(f"/api/v1/directory/branches/{branch_id}").json()
            assert detail["status"] == "published" and detail["location_review"]["type"] == "head_office"
            assert detail["location_review"]["source_url"] == "https://example.org/contact"
            results = client.get("/api/v1/directory/search", params={"q": "London"}).json()["items"]
            assert results[0]["location_review"]["type"] == "head_office"
            assert client.post(path, json={**payload,"location_type":"unknown"}).status_code == 201
            assert [item["id"] for item in client.get(queue).json()["items"]] == [branch_id]
            assert client.get(f"/api/v1/directory/branches/{branch_id}").json()["location_review"]["type"] == "unknown"
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_identity_reviewer, None)
        engine.dispose()


def test_classification_impact_report_does_not_mutate_published_records():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    provider = Provider(trading_name="Example", provider_type="funeral_director", status="published")
    provider.branches = [Branch(branch_name="Crossbones Graveyard", address_line_1="1 High Street", town_city="London", postcode="EC2V 5AA", status="published")]
    db.add(provider); db.flush()
    candidate = OvertureCandidate(gers_id="test-graveyard", candidate_name="Crossbones Graveyard", postcode="EC2V 5AA",
        outcome="auto_approved_published", status="auto_approved_published", branch_id=provider.branches[0].id,
        raw_data={"name":"Crossbones Graveyard", "taxonomy_primary":"funeral_service"}, assessment={"service_class":"funeral_director_candidate"})
    db.add(candidate); db.commit()
    report = classification_impact(db)
    assert report["candidate_count"] == report["changed_count"] == report["published_funeral_director_links"] == 1
    assert report["changes"][0]["current_rule_class"] == "cemetery"
    assert candidate.outcome == "auto_approved_published" and provider.branches[0].status == "published"
    db.close(); engine.dispose()


def test_related_service_search_is_separate_and_only_includes_published_categories(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); factory = sessionmaker(bind=engine)
    with factory() as db:
        for name, kind, status in [("The Garden", "cemetery", "published"), ("Willow Woodland Burial Ground", "cemetery", "published"), ("Woodland Place", "woodland_burial", "published"), ("Flowers", "florist", "published"), ("Draft cemetery", "cemetery", "draft"), ("Funeral care", "funeral_director", "published")]:
            provider = Provider(trading_name=name, provider_type=kind, status=status)
            provider.branches = [Branch(branch_name=name, address_line_1="1 High Street", town_city="London", postcode="EC2V 5AA", latitude=51.5, longitude=-.1, status=status)]
            db.add(provider)
        db.commit()
    def override_db():
        db = factory()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(providers, "_resolve_search_centre", lambda _: ({"latitude": 51.5, "longitude": -.1}, "London"))
    try:
        with TestClient(app) as client:
            params = {"q":"London", "radius_miles":2, "category":"cemetery"}
            result = client.get("/api/v1/directory/search", params=params).json()
            assert result["total"] == 2
            branch_id = next(row["id"] for row in result["items"] if row["branch_name"] == "The Garden")
            assert client.get(f"/api/v1/directory/services/{branch_id}").json()["category_label"] == "Cemeteries and burial grounds"
            assert client.get(f"/api/v1/directory/branches/{branch_id}").status_code == 404
            woodland = client.get("/api/v1/directory/search", params={**params,"category":"woodland_burial"}).json()
            assert {row["branch_name"] for row in woodland["items"]} == {"Willow Woodland Burial Ground", "Woodland Place"}
            assert client.get("/api/v1/directory/search", params={**params, "category":"invalid"}).status_code == 422
            assert client.get("/api/v1/directory/search", params={"q":"London"}).json()["total"] == 1
    finally:
        app.dependency_overrides.pop(get_db, None); engine.dispose()


def test_postcode_radius_search_orders_and_paginates_published_branches(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    db = factory()
    provider = Provider(trading_name="Example", provider_type="funeral_director", status="published")
    provider.branches = [
        Branch(branch_name="Near", address_line_1="1 High Street", town_city="Grays", postcode="RM17 5LS", latitude=51.4862, longitude=0.3246, status="published", services=[]),
        Branch(branch_name="Nearby", address_line_1="2 High Street", town_city="Orsett", postcode="RM16 3HB", latitude=51.5124, longitude=0.3655, status="published", services=[]),
        Branch(branch_name="Far", address_line_1="3 High Street", town_city="Far Away", postcode="RM16 3HB", latitude=52.5, longitude=0.3655, status="published", services=[]),
        Branch(branch_name="Draft", address_line_1="4 High Street", town_city="Grays", postcode="RM17 5LS", latitude=51.4862, longitude=0.3246, status="draft", services=[]),
    ]
    db.add(provider)
    db.commit()
    draft_id = next(branch.id for branch in provider.branches if branch.status == "draft")
    db.close()
    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(providers, "lookup_postcodes", lambda values: {values[0]: {"latitude": 51.4862, "longitude": 0.3246}})
    try:
        with TestClient(app) as client:
            result = client.get("/api/v1/directory/search", params={"q": "RM17 5LS", "radius_miles": 5, "limit": 1}).json()
            assert result["total"] == 2 and result["items"][0]["branch_name"] == "Near"
            assert result["items"][0]["distance_miles"] == 0
            result2 = client.get("/api/v1/directory/search", params={"q": "RM17 5LS", "radius_miles": 5, "limit": 1, "offset": 1}).json()
            assert result2["items"][0]["branch_name"] == "Nearby"
            assert client.get(f"/api/v1/directory/branches/{result['items'][0]['id']}").status_code == 200
            assert client.get(f"/api/v1/directory/branches/{draft_id}").status_code == 404
            assert client.get("/api/v1/directory/branches/999999").status_code == 404
            assert client.get("/api/v1/directory/search", params={"q": "zz", "radius_miles": 101}).status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_town_lookup_refuses_to_guess_ambiguous_locations(monkeypatch):
    def response(rows):
        return io.BytesIO(json.dumps({"status": 200, "result": rows}).encode())
    match = {"name_1": "Grays", "local_type": "Town", "country": "England", "latitude": 51.47, "longitude": .32, "county_unitary": "Thurrock"}
    monkeypatch.setattr(providers.urllib.request, "urlopen", lambda *_a, **_k: response([match]))
    point, name = providers._resolve_search_centre("Grays")
    assert point["latitude"] == 51.47 and name == "Grays, Thurrock"
    monkeypatch.setattr(providers.urllib.request, "urlopen", lambda *_a, **_k: response([match, {**match, "county_unitary": "Elsewhere"}]))
    with pytest.raises(HTTPException) as exc:
        providers._resolve_search_centre("Grays")
    assert exc.value.status_code == 409


def test_standard_package_prices_take_priority_over_other_items_in_listing():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    provider = Provider(trading_name="Example", provider_type="funeral_director", status="published")
    branch = Branch(branch_name="Example", address_line_1="1 High Street", town_city="Grays",
                    postcode="RM17 5LS", status="published", services=[])
    provider.branches = [branch]
    db.add(provider)
    db.flush()
    common = {"provider_id": provider.id, "branch_id": branch.id, "amount": 100,
              "currency": "GBP", "price_basis": "fixed", "source_name": "Example",
              "source_url": "https://example.com/prices", "source_rights_basis": "Public",
              "evidence_sha256": "a" * 64, "review_status": "approved"}
    for i in range(35):
        db.add(PricingEvidence(**common, service_category="additional_product_service",
                               service_name=f"Extra {i}", fee_type="item"))
    db.add(PricingEvidence(**common, service_category="unattended_cremation",
                           service_name="Unattended cremation", fee_type="package"))
    db.commit()
    prices = providers._public_price_rows(db, provider, branch)
    assert len(prices) == 30
    assert prices[0]["service_category"] == "unattended_cremation"
    db.close()
    engine.dispose()


def test_postcode_district_uses_its_approximate_centre(monkeypatch):
    def response(request, **_kwargs):
        assert request.full_url.endswith("/outcodes/RM16")
        return io.BytesIO(json.dumps({"status": 200, "result": {"latitude": 51.49, "longitude": 0.34}}).encode())
    monkeypatch.setattr(providers.urllib.request, "urlopen", response)
    point, label = providers._resolve_search_centre("rm16")
    assert point["latitude"] == 51.49
    assert "RM16" in label and "approximate" in label


def test_unique_town_takes_precedence_over_hamlet(monkeypatch):
    rows = [{"name_1": "Rochford", "local_type": "Hamlet", "country": "England", "latitude": 52.3, "longitude": -2.5},
            {"name_1": "Rochford", "local_type": "Town", "country": "England", "latitude": 51.58, "longitude": .70, "county_unitary": "Essex"}]
    monkeypatch.setattr(providers.urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(json.dumps({"status": 200, "result": rows}).encode()))
    point, label = providers._resolve_search_centre("Rochford")
    assert point["latitude"] == 51.58 and label == "Rochford, Essex"


def test_authority_search_requires_exact_english_boundary(monkeypatch):
    def response(request, **_kwargs):
        if "postcodes.io" in request.full_url:
            return io.BytesIO(json.dumps({"status": 200, "result": []}).encode())
        rows = [{"name": "Thurrock", "category": "boundary", "type": "administrative", "lat": "51.508", "lon": "0.396", "address": {"state": "England", "country_code": "gb"}}]
        return io.BytesIO(json.dumps(rows).encode())
    monkeypatch.setattr(providers.urllib.request, "urlopen", response)
    point, label = providers._resolve_search_centre("Thurrock")
    assert point["latitude"] == "51.508" and "approximate" in label
    with pytest.raises(HTTPException) as exc:
        providers._resolve_search_centre("Somewhere else")
    assert exc.value.status_code == 404


def test_public_listing_provenance_contains_only_linked_overture_assessment():
    from datetime import datetime, timezone
    from app.models import OvertureCandidate
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    provider = Provider(trading_name="Example", provider_type="funeral_director", status="published")
    branch = Branch(branch_name="Example", address_line_1="1 High Street", town_city="Grays", postcode="RM17 5LS", status="published", services=[])
    provider.branches = [branch]
    db.add(provider)
    db.flush()
    db.add(OvertureCandidate(gers_id="example", candidate_name="Example", branch_id=branch.id,
                             provider_id=provider.id, source_release="2026-10-21.0",
                             last_checked_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
                             raw_data={"private_internal_value": "must not be exposed"}))
    db.commit()
    details = providers._listing_provenance(db, [branch.id])[branch.id]
    assert details["listing_source"] == "Overture Places"
    assert details["source_release"] == "2026-10-21.0"
    assert details["candidate_last_checked_at"].date().isoformat() == "2026-11-01"
    assert details["provider_assessment"] == "not_independently_assessed"
    assert "private_internal_value" not in str(details)
    assert providers._listing_provenance(db, [branch.id + 999]) == {}
    db.close()
    engine.dispose()


def test_combined_cemetery_crematorium_appears_in_both_and_pet_sites_stay_hidden(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); factory = sessionmaker(bind=engine)
    with factory() as db:
        for name, kind in [("Basildon Cemetery & Crematorium", "cemetery"), ("Quiet Cemetery", "cemetery"), ("Cemetery", "cemetery"), ("Essex Pet Crematorium", "crematorium"), ("Human Crematorium", "crematorium")]:
            provider = Provider(trading_name=name, provider_type=kind, status="published")
            provider.branches = [Branch(branch_name=name, address_line_1="1 High Street", town_city="London", postcode="EC2V 5AA", latitude=51.5, longitude=-.1, status="published")]
            db.add(provider)
        db.commit()
    def override_db():
        with factory() as db: yield db
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(providers, "_resolve_search_centre", lambda _: ({"latitude": 51.5, "longitude": -.1}, "London"))
    try:
        with TestClient(app) as client:
            query = {"q":"London", "radius_miles":2}
            crem = client.get("/api/v1/directory/search", params={**query,"category":"crematorium"}).json()
            cemetery = client.get("/api/v1/directory/search", params={**query,"category":"cemetery"}).json()
            assert {r["branch_name"] for r in crem["items"]} == {"Basildon Cemetery & Crematorium", "Human Crematorium"}
            assert {r["branch_name"] for r in cemetery["items"]} == {"Basildon Cemetery & Crematorium", "Quiet Cemetery"}
            counts = {r["id"]:r["published_count"] for r in client.get("/api/v1/directory/services/categories").json()["items"]}
            assert counts["crematorium"] == 2
    finally:
        app.dependency_overrides.pop(get_db, None); engine.dispose()


def test_woodland_search_requires_accepted_service_evidence_for_ambiguous_name(monkeypatch):
    from app.models import SourceObservation
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); factory = sessionmaker(bind=engine)
    with factory() as db:
        for name, review in [("Herongate Wood Cemetery", "accepted"), ("Woodside Cemetery", "pending")]:
            provider = Provider(trading_name=name, provider_type="cemetery", status="published")
            branch = Branch(branch_name=name, address_line_1="1 High Street", town_city="London", postcode="EC2V 5AA", latitude=51.5, longitude=-.1, status="published")
            provider.branches = [branch]; db.add(provider); db.flush()
            db.add(SourceObservation(branch_id=branch.id, source_type="verified_woodland_burial", source_name="Operator", source_url="https://example.org/", review_status=review))
        db.commit()
    def override_db():
        with factory() as db: yield db
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(providers, "_resolve_search_centre", lambda _: ({"latitude": 51.5, "longitude": -.1}, "London"))
    try:
        with TestClient(app) as client:
            result = client.get("/api/v1/directory/search", params={"q":"London", "radius_miles":2, "category":"woodland_burial"}).json()
            assert [r["branch_name"] for r in result["items"]] == ["Herongate Wood Cemetery"]
            counts = {r["id"]:r["published_count"] for r in client.get("/api/v1/directory/services/categories").json()["items"]}
            assert counts["woodland_burial"] == 1
    finally:
        app.dependency_overrides.pop(get_db, None); engine.dispose()


def test_non_director_search_filter_retains_explicit_directors():
    engine = create_engine("sqlite://"); Base.metadata.create_all(engine); db = sessionmaker(bind=engine)()
    for name in ("Crossroads Care Staffordshire", "Funeral Flowers In Cheltenham", "Countess of Huntingdon's Chapel", "Chapel Funeral Directors", "Halifax Chapel Of Repose"):
        provider=Provider(trading_name=name, provider_type="funeral_director", status="published")
        provider.branches=[Branch(branch_name=name,address_line_1="1 High Street",town_city="Bath",postcode="BA1 1AA",status="published")]; db.add(provider)
    db.commit()
    names={b.branch_name for b in db.query(Branch).join(Provider).filter(providers._obvious_non_director_filter()).all()}
    assert names == {"Chapel Funeral Directors", "Halifax Chapel Of Repose"}
    db.close(); engine.dispose()
