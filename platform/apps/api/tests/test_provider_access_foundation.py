from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Branch, Provider, ProviderAccessRequest
from app.identity_review_auth import require_identity_reviewer
from app.database import get_db
from app.main import app
from app.routers.provider_access import limit_intake


def test_access_request_is_category_neutral_and_does_not_change_publication():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    provider = Provider(trading_name="Example", provider_type="funeral_director", status="published")
    branch = Branch(branch_name="Example", address_line_1="1 High Street", town_city="Grays",
                    postcode="RM17 5LS", status="published")
    provider.branches = [branch]
    db.add(provider)
    db.flush()
    db.add_all([
        ProviderAccessRequest(branch_id=branch.id, service_category="funeral_director",
                              business_name="Example", contact_name="Alex", contact_email="a@example.org"),
        ProviderAccessRequest(service_category="florist", business_name="Flowers",
                              contact_name="Sam", contact_email="s@example.org"),
    ])
    db.commit()
    assert db.query(ProviderAccessRequest).count() == 2
    assert all(request.status == "pending" for request in db.query(ProviderAccessRequest))
    assert provider.status == "published" and branch.status == "published"
    db.close()
    engine.dispose()


def test_new_business_request_is_accepted_without_an_overture_listing_and_review_is_private():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[limit_intake] = lambda: None
    try:
        with TestClient(app) as client:
            payload = {"service_category": "florist", "business_name": "Independent Flowers",
                       "contact_name": "Sam", "contact_email": "sam@example.org"}
            result = client.post("/api/v1/provider-access/requests", json=payload)
            assert result.status_code == 201
            assert "does not create an account" in result.json()["message"]
            assert client.get("/api/v1/provider-access/requests").status_code == 401
            assert client.post("/api/v1/provider-access/requests", json={**payload, "branch_id": 999}).status_code == 404
        with factory() as db:
            assert db.query(Provider).count() == 0
            assert db.query(ProviderAccessRequest).one().service_category == "florist"
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(limit_intake, None)
        engine.dispose()


def test_verified_account_is_restricted_to_its_branch_and_prices_need_review(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[limit_intake] = lambda: None
    app.dependency_overrides[require_identity_reviewer] = lambda: "reviewer"
    try:
        with factory() as db:
            first = Provider(trading_name="First", provider_type="funeral_director", status="published")
            first.branches = [Branch(branch_name="First", address_line_1="1 High Street", town_city="Grays", postcode="RM17 5LS", status="published")]
            second = Provider(trading_name="Second", provider_type="funeral_director", status="published")
            second.branches = [Branch(branch_name="Second", address_line_1="2 High Street", town_city="Grays", postcode="RM17 5LS", status="published")]
            db.add_all([first, second]); db.commit()
            first_id, second_id = first.branches[0].id, second.branches[0].id
        with TestClient(app) as client:
            payload = {"branch_id": first_id, "service_category": "funeral_director", "business_name": "First", "contact_name": "Alex", "contact_email": "alex@example.org", "password": "a long password for testing"}
            assert client.post("/api/v1/provider-access/requests", json=payload).status_code == 201
            login = {"email": "alex@example.org", "password": payload["password"]}
            assert client.post("/api/v1/provider-access/login", json=login).status_code == 401
            assert client.post("/api/v1/provider-access/requests/1/verify", json={"branch_id": first_id, "verification_notes": "Confirmed authority using established business contact."}).status_code == 200
            token = client.post("/api/v1/provider-access/login", json=login).json()["token"]
            headers = {"Authorization": f"Bearer {token}"}
            assert client.patch(f"/api/v1/provider-access/my-listings/{second_id}/contact", json={"telephone": "123"}, headers=headers).status_code == 404
            assert client.patch(f"/api/v1/provider-access/my-listings/{first_id}/contact", json={"telephone": "123"}, headers=headers).status_code == 200
            price = {"service_category": "attended_funeral", "service_name": "Attended funeral", "fee_type": "package", "amount": "1000.00", "source_url": "https://example.org/prices"}
            old_price = client.post(f"/api/v1/provider-access/my-listings/{first_id}/prices", json=price, headers=headers)
            assert old_price.status_code == 201
            assert client.get(f"/api/v1/directory/branches/{first_id}").json()["prices"] == []
            old_id = old_price.json()["id"]
            assert client.post(f"/api/v1/evidence/pricing/{old_id}/decision", json={"review_status": "approved"}).status_code == 200
            replacement = client.post(f"/api/v1/provider-access/my-listings/{first_id}/prices", json={**price, "amount": "1200", "replaces_price_id": old_id}, headers=headers)
            assert replacement.status_code == 201
            assert client.get(f"/api/v1/directory/branches/{first_id}").json()["prices"][0]["amount"] == "1000.00"
            assert client.post(f"/api/v1/evidence/pricing/{replacement.json()['id']}/decision", json={"review_status": "approved"}).status_code == 200
            assert [p["amount"] for p in client.get(f"/api/v1/directory/branches/{first_id}").json()["prices"]] == ["1200.00"]
            assert client.post(f"/api/v1/evidence/pricing/{old_id}/decision", json={"review_status": "approved"}).status_code == 409
            assert client.post("/api/v1/provider-access/logout", headers=headers).status_code == 200
            assert client.get("/api/v1/provider-access/my-listings", headers=headers).status_code == 401
            fresh_token = client.post("/api/v1/provider-access/login", json=login).json()["token"]
            assert client.post("/api/v1/provider-access/recovery-requests", json={"email": "alex@example.org"}).status_code == 200
            recovery = client.post("/api/v1/provider-access/recovery-requests/1/verify", json={"verification_notes": "Verified identity through known business contact."})
            assert recovery.status_code == 200
            code = recovery.json()["code"]
            reset = {"token": code, "password": "replacement long password"}
            assert client.post("/api/v1/provider-access/recover", json=reset).status_code == 200
            assert client.post("/api/v1/provider-access/recover", json=reset).status_code == 400
            assert client.get("/api/v1/provider-access/my-listings", headers={"Authorization": f"Bearer {fresh_token}"}).status_code == 401
            assert client.post("/api/v1/provider-access/login", json=login).status_code == 401
            assert client.post("/api/v1/provider-access/login", json={**login, "password": reset["password"]}).status_code == 200
            new_request = {"service_category": "florist", "business_name": "Independent Flowers", "contact_name": "Sam", "contact_email": "sam@example.org", "password": "another long password"}
            assert client.post("/api/v1/provider-access/requests", json=new_request).status_code == 201
            new_decision = {"address_line_1": "5 High Street", "town_city": "Grays", "postcode": "RM17 5LS", "verification_notes": "Confirmed business authority using established contact details."}
            new_result = client.post("/api/v1/provider-access/requests/2/verify-new", json=new_decision)
            assert new_result.status_code == 200
            with factory() as db:
                new_branch = db.get(Branch, new_result.json()["branch_id"])
                assert new_branch.status == "draft" and new_branch.provider.provider_type == "florist"
            assert client.post("/api/v1/provider-access/requests/2/publish").status_code == 409
            third_request = {**new_request, "service_category": "funeral_director", "business_name": "New Director", "contact_email": "third@example.org"}
            assert client.post("/api/v1/provider-access/requests", json=third_request).status_code == 201
            decision = client.post("/api/v1/provider-access/requests/3/verify-new", json=new_decision)
            assert decision.status_code == 200
            monkeypatch.setattr("app.routers.provider_access.lookup_postcodes", lambda _: {"RM17 5LS": {"latitude": 51.48, "longitude": .32, "country": "England"}})
            assert client.post("/api/v1/provider-access/requests/3/publish").status_code == 200
            public = client.get(f"/api/v1/directory/branches/{decision.json()['branch_id']}").json()
            assert public["listing_provenance"]["listing_source"] == "Business registration"
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(limit_intake, None)
        app.dependency_overrides.pop(require_identity_reviewer, None)
        engine.dispose()
