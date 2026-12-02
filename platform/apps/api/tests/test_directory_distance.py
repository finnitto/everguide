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
from app.models import Branch, Provider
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
