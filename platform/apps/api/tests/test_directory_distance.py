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
from app.models import Branch, PricingEvidence, Provider
from app.routers import providers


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
