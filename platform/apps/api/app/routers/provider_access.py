"""Intake for provider registration and listing claims.

Submitting a request does not verify a person, create an account, or publish a listing.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import math
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator, model_validator
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.identity_review_auth import require_identity_reviewer
from app.models import Branch, Provider, ProviderAccessRequest, BusinessAccount, BusinessSession, BusinessListingAccess, BusinessRecovery, AuditEvent, PricingEvidence, SourceObservation
from app.candidate_quality import is_valid_uk_postcode
from app.overture_publication import lookup_postcodes
from app.service_categories import REGISTRATION_TO_DIRECTORY

router = APIRouter(prefix="/api/v1/provider-access", tags=["provider access"])
SERVICE_CATEGORIES = {"funeral_director", "other", *REGISTRATION_TO_DIRECTORY.keys()}
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, salt, _ = stored.split("$")
        return algorithm == "scrypt" and hmac.compare_digest(hash_password(password, salt), stored)
    except (ValueError, TypeError):
        return False


def current_account(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Please sign in.")
    token_hash = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    session = db.query(BusinessSession).filter(BusinessSession.token_hash == token_hash).first()
    now = datetime.now(timezone.utc)
    if not session:
        raise HTTPException(401, "Your session has expired. Please sign in.")
    expires_at = session.expires_at if session.expires_at.tzinfo else session.expires_at.replace(tzinfo=timezone.utc)
    account = db.get(BusinessAccount, session.account_id)
    if expires_at <= now or not account or account.status != "active":
        raise HTTPException(401, "Your session has expired. Please sign in.")
    return account


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class RecoveryRequestInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class RecoveryDecisionInput(BaseModel):
    verification_notes: str = Field(min_length=20, max_length=2000)


class RecoveryCompleteInput(BaseModel):
    token: str = Field(min_length=30, max_length=100)
    password: str = Field(min_length=12, max_length=128)




class AccessRequestInput(BaseModel):
    branch_id: int | None = Field(default=None, gt=0)
    service_category: str = Field(max_length=60)
    business_name: str = Field(min_length=1, max_length=240)
    contact_name: str = Field(min_length=1, max_length=240)
    contact_email: str = Field(min_length=3, max_length=254)
    contact_telephone: str | None = Field(default=None, max_length=40)
    business_website: str | None = Field(default=None, max_length=500)
    business_postcode: str | None = Field(default=None, max_length=12)
    information: str | None = Field(default=None, max_length=2000)
    password: str | None = Field(default=None, min_length=12, max_length=128)

    @model_validator(mode="after")
    def online_memorial_needs_website(self):
        if self.service_category == "online_memorial" and not self.business_website:
            raise ValueError("Online memorial platforms must provide a website")
        return self

    @field_validator("business_name", "contact_name", "contact_email", "service_category")
    @classmethod
    def strip_required(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("This field is required")
        return value

    @field_validator("service_category")
    @classmethod
    def valid_category(cls, value):
        if value not in SERVICE_CATEGORIES:
            raise ValueError("Select a supported service category")
        return value

    @field_validator("contact_email")
    @classmethod
    def valid_email(cls, value):
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value.lower()

    @field_validator("business_website")
    @classmethod
    def valid_website(cls, value):
        if value and value.strip():
            value = value.strip()
            try:
                parsed = urlparse(value)
                valid = parsed.scheme in {"http", "https"} and bool(parsed.hostname) and not parsed.username and not parsed.password
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("Enter a valid website URL")
            return value
        return None


def limit_intake(request: Request):
    """Limit unauthenticated requests; do not trust client-supplied proxy headers."""
    client = request.client.host if request.client else "unknown"
    key = "provider-access-intake:" + hashlib.sha256(client.encode()).hexdigest()
    try:
        redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        count = redis.eval("local n = redis.call('INCR', KEYS[1]); if n == 1 then redis.call('EXPIRE', KEYS[1], 3600) end; return n", 1, key)
        if count > 10:
            raise HTTPException(429, "Too many requests. Please try again later.")
    except RedisError:
        raise HTTPException(503, "Registration is temporarily unavailable. Please try again later.")


@router.post("/login", dependencies=[Depends(limit_intake)])
def login(payload: LoginInput, db: Session = Depends(get_db)):
    account = db.query(BusinessAccount).filter(BusinessAccount.email == payload.email.strip().lower()).first()
    if not account or account.status != "active" or not verify_password(payload.password, account.password_hash):
        raise HTTPException(401, "Sign-in details were not recognised or access has not been approved.")
    token = secrets.token_urlsafe(32)
    db.add(BusinessSession(account_id=account.id, token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=datetime.now(timezone.utc) + timedelta(hours=8)))
    db.commit()
    return {"token": token, "expires_in": 28800}


@router.post("/recovery-requests", dependencies=[Depends(limit_intake)])
def request_recovery(payload: RecoveryRequestInput, db: Session = Depends(get_db)):
    account = db.query(BusinessAccount).filter(BusinessAccount.email == payload.email.strip().lower(), BusinessAccount.status == "active").first()
    if account and not db.query(BusinessRecovery).filter(BusinessRecovery.account_id == account.id, BusinessRecovery.status == "pending").first():
        db.add(BusinessRecovery(account_id=account.id))
        db.commit()
    return {"message": "If the account is eligible, a recovery request has been recorded for verification."}


@router.get("/recovery-requests", dependencies=[Depends(require_identity_reviewer)])
def list_recovery_requests(db: Session = Depends(get_db)):
    rows = db.query(BusinessRecovery, BusinessAccount).join(BusinessAccount).filter(BusinessRecovery.status == "pending").order_by(BusinessRecovery.created_at).limit(200).all()
    return {"items": [{"id": row.id, "email": account.email, "created_at": row.created_at} for row, account in rows]}


@router.post("/recovery-requests/{recovery_id}/verify")
def verify_recovery(recovery_id: int, payload: RecoveryDecisionInput, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    row = db.query(BusinessRecovery).filter(BusinessRecovery.id == recovery_id).with_for_update().first()
    if not row or row.status != "pending":
        raise HTTPException(404, "Pending recovery request not found")
    if len(payload.verification_notes.strip()) < 20:
        raise HTTPException(422, "Describe how the account holder was verified.")
    account = db.get(BusinessAccount, row.account_id)
    if not account or account.status != "active":
        raise HTTPException(409, "Account is not eligible for recovery.")
    db.query(BusinessRecovery).filter(BusinessRecovery.account_id == account.id, BusinessRecovery.status == "issued").update({"status": "superseded"}, synchronize_session=False)
    token = secrets.token_urlsafe(32)
    row.token_hash = hashlib.sha256(token.encode()).hexdigest()
    row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)
    row.status = "issued"
    db.add(AuditEvent(entity_type="business_account", entity_id=account.id, action="recovery_verified", actor=reviewer,
                      detail={"recovery_id": row.id, "verification_notes": payload.verification_notes.strip()}))
    db.commit()
    return {"code": token, "expires_in_minutes": 30, "message": "Share this code securely with the verified account holder. It is shown only once."}


@router.post("/recover", dependencies=[Depends(limit_intake)])
def complete_recovery(payload: RecoveryCompleteInput, db: Session = Depends(get_db)):
    digest = hashlib.sha256(payload.token.encode()).hexdigest()
    row = db.query(BusinessRecovery).filter(BusinessRecovery.token_hash == digest).with_for_update().first()
    now = datetime.now(timezone.utc)
    expires = row.expires_at if row and row.expires_at and row.expires_at.tzinfo else (row.expires_at.replace(tzinfo=timezone.utc) if row and row.expires_at else None)
    if not row or row.status != "issued" or not expires or expires <= now:
        raise HTTPException(400, "The recovery code is invalid or expired.")
    account = db.get(BusinessAccount, row.account_id)
    if not account or account.status != "active":
        raise HTTPException(400, "The recovery code is invalid or expired.")
    account.password_hash = hash_password(payload.password)
    db.query(BusinessSession).filter(BusinessSession.account_id == account.id).delete()
    db.query(BusinessRecovery).filter(BusinessRecovery.account_id == account.id, BusinessRecovery.status.in_(("pending", "issued"))).update({"status": "used"}, synchronize_session=False)
    db.add(AuditEvent(entity_type="business_account", entity_id=account.id, action="password_reset", actor=f"business:{account.id}", detail={"recovery_id": row.id}))
    db.commit()
    return {"message": "Your password has been changed. Sign in with the new password."}


@router.post("/requests", status_code=201, dependencies=[Depends(limit_intake)])
def create_request(payload: AccessRequestInput, db: Session = Depends(get_db)):
    if payload.branch_id is not None:
        branch = db.get(Branch, payload.branch_id)
        provider = db.get(Provider, branch.provider_id) if branch else None
        if not branch or not provider or branch.status != "published" or provider.status != "published":
            raise HTTPException(404, "Listing not found")
    values = payload.model_dump(exclude={"password"})
    account = None
    if payload.password is not None:
        if db.query(BusinessAccount).filter(BusinessAccount.email == payload.contact_email).first():
            raise HTTPException(409, "The request could not be submitted. Please sign in or contact support.")
        account = BusinessAccount(email=payload.contact_email, password_hash=hash_password(payload.password))
        db.add(account)
        db.flush()
    row = ProviderAccessRequest(**values, account_id=account.id if account else None)
    db.add(row)
    db.commit()
    return {"message": ("Your account request has been recorded for verification. Access and publication are not automatic." if account else
                        "Your request has been recorded for review. This does not create an account or publish a listing.")}


@router.get("/requests", dependencies=[Depends(require_identity_reviewer)])
def list_requests(db: Session = Depends(get_db)):
    rows = db.query(ProviderAccessRequest).order_by(ProviderAccessRequest.created_at.desc()).limit(200).all()
    return {"items": [{"id": row.id, "branch_id": row.branch_id, "has_account": row.account_id is not None, "service_category": row.service_category,
                       "is_new_business": bool(row.branch_id and db.query(SourceObservation.id).join(Branch, SourceObservation.branch_id == Branch.id).filter(SourceObservation.branch_id == row.branch_id, SourceObservation.source_type == "business_registration", Branch.status == "draft").first()),
                       "business_name": row.business_name, "contact_name": row.contact_name,
                       "contact_email": row.contact_email, "contact_telephone": row.contact_telephone,
                       "business_website": row.business_website, "business_postcode": row.business_postcode,
                       "information": row.information, "status": row.status, "created_at": row.created_at}
                      for row in rows]}


class AccessDecision(BaseModel):
    branch_id: int = Field(gt=0)
    verification_notes: str = Field(min_length=20, max_length=2000)


class NewBusinessDecision(BaseModel):
    address_line_1: str = Field(min_length=3, max_length=240)
    town_city: str = Field(min_length=2, max_length=120)
    postcode: str = Field(min_length=5, max_length=12)
    verification_notes: str = Field(min_length=20, max_length=2000)


class OnlineBusinessDecision(BaseModel):
    verification_notes: str = Field(min_length=20, max_length=2000)


@router.post("/requests/{request_id}/verify")
def verify_request(request_id: int, payload: AccessDecision, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Grant one branch only, after a reviewer records how authority was checked."""
    row = db.query(ProviderAccessRequest).filter(ProviderAccessRequest.id == request_id).with_for_update().first()
    if not row:
        raise HTTPException(404, "Request not found")
    if row.status != "pending" or not row.account_id:
        raise HTTPException(409, "This request cannot be verified for account access.")
    if len(payload.verification_notes.strip()) < 20:
        raise HTTPException(422, "Describe how the person's authority was verified.")
    branch = db.query(Branch).filter(Branch.id == payload.branch_id).with_for_update().first()
    if not branch:
        raise HTTPException(404, "Branch not found")
    provider = db.get(Provider, branch.provider_id)
    if not provider or branch.status != "published" or provider.status != "published":
        raise HTTPException(409, "This listing is no longer public. Review it before granting access.")
    requested_type = REGISTRATION_TO_DIRECTORY.get(row.service_category, row.service_category)
    if requested_type != "other" and requested_type != provider.provider_type:
        raise HTTPException(409, "The requested service category does not match this listing. Review the claim before granting access.")
    if row.branch_id and row.branch_id != branch.id:
        raise HTTPException(409, "The request is for a different listing.")
    if db.query(BusinessListingAccess).filter(BusinessListingAccess.branch_id == branch.id, BusinessListingAccess.account_id != row.account_id).first():
        raise HTTPException(409, "This listing already has a verified account. Resolve the competing claim first.")
    account = db.get(BusinessAccount, row.account_id)
    if not account or account.status != "pending":
        raise HTTPException(409, "The associated account cannot be activated.")
    db.add(BusinessListingAccess(account_id=account.id, branch_id=branch.id, granted_by=reviewer))
    row.branch_id = branch.id
    row.status = "verified"
    row.reviewer_id = reviewer
    row.reviewed_at = datetime.now(timezone.utc)
    account.status = "active"
    db.add(AuditEvent(entity_type="provider_access_request", entity_id=row.id, action="verified", actor=reviewer,
                      detail={"branch_id": branch.id, "verification_notes": payload.verification_notes.strip()}))
    db.commit()
    return {"message": "Access to this branch was granted. Publication is unchanged."}


@router.post("/requests/{request_id}/verify-new")
def verify_new_request(request_id: int, payload: NewBusinessDecision, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    row = db.query(ProviderAccessRequest).filter(ProviderAccessRequest.id == request_id).with_for_update().first()
    if not row:
        raise HTTPException(404, "Request not found")
    if row.status != "pending" or row.branch_id or not row.account_id:
        raise HTTPException(409, "This request cannot create a new business listing.")
    if row.service_category == "online_memorial":
        raise HTTPException(409, "Use the online-service verification workflow for this request.")
    if not is_valid_uk_postcode(payload.postcode.strip()) or len(payload.verification_notes.strip()) < 20:
        raise HTTPException(422, "Provide a valid postcode and describe how authority was checked.")
    account = db.get(BusinessAccount, row.account_id)
    if not account or account.status != "pending":
        raise HTTPException(409, "The associated account cannot be activated.")
    postcode = " ".join(payload.postcode.upper().split())
    if db.query(Branch).filter(Branch.postcode == postcode, Branch.branch_name.ilike(row.business_name)).first():
        raise HTTPException(409, "A matching listing already exists. Check for duplicates before continuing.")
    provider_type = REGISTRATION_TO_DIRECTORY.get(row.service_category, row.service_category)
    provider = Provider(trading_name=row.business_name, provider_type=provider_type, website=row.business_website, status="draft")
    branch = Branch(branch_name=row.business_name, address_line_1=payload.address_line_1.strip(), town_city=payload.town_city.strip(), postcode=postcode, website=row.business_website, status="draft")
    provider.branches = [branch]
    db.add(provider)
    db.flush()
    db.add(SourceObservation(provider_id=provider.id, branch_id=branch.id, source_type="business_registration", source_name=row.business_name,
                             source_url=row.business_website, observed_data={"service_category": row.service_category}, review_status="accepted"))
    db.add(BusinessListingAccess(account_id=account.id, branch_id=branch.id, granted_by=reviewer))
    row.branch_id = branch.id
    row.status = "verified"
    row.reviewer_id = reviewer
    row.reviewed_at = datetime.now(timezone.utc)
    account.status = "active"
    db.add(AuditEvent(entity_type="provider_access_request", entity_id=row.id, action="verified_new_business", actor=reviewer,
                      detail={"branch_id": branch.id, "verification_notes": payload.verification_notes.strip(), "source": "business_submission"}))
    db.commit()
    return {"message": "Business account and draft listing created. The listing is not yet public.", "branch_id": branch.id}


@router.post("/requests/{request_id}/verify-online")
def verify_online_request(request_id: int, payload: OnlineBusinessDecision, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    row = db.query(ProviderAccessRequest).filter(ProviderAccessRequest.id == request_id).with_for_update().first()
    if not row or row.status != "pending" or row.branch_id or not row.account_id or row.service_category != "online_memorial":
        raise HTTPException(409, "This request cannot create an online memorial listing.")
    if not row.business_website or len(payload.verification_notes.strip()) < 20:
        raise HTTPException(422, "A website and verification notes are required.")
    account = db.get(BusinessAccount, row.account_id)
    if not account or account.status != "pending":
        raise HTTPException(409, "The associated account cannot be activated.")
    if db.query(Provider).filter(Provider.provider_type == "online_memorial", Provider.website == row.business_website).first():
        raise HTTPException(409, "A listing with this website exists. Check for duplicates.")
    provider = Provider(trading_name=row.business_name, provider_type="online_memorial", website=row.business_website, status="draft")
    # Empty legacy address fields mean not applicable. No postcode, location or
    # map point is invented for a non-geographic service.
    branch = Branch(branch_name=row.business_name, address_line_1="", town_city="", postcode="", website=row.business_website, status="draft")
    provider.branches = [branch]; db.add(provider); db.flush()
    db.add(SourceObservation(provider_id=provider.id, branch_id=branch.id, source_type="business_registration", source_name=row.business_name,
                             source_url=row.business_website, observed_data={"service_category":"online_memorial", "scope":"online"}, review_status="accepted"))
    db.add(BusinessListingAccess(account_id=account.id, branch_id=branch.id, granted_by=reviewer))
    row.branch_id = branch.id; row.status = "verified"; row.reviewer_id = reviewer; row.reviewed_at = datetime.now(timezone.utc); account.status = "active"
    db.add(AuditEvent(entity_type="provider_access_request", entity_id=row.id, action="verified_online_business", actor=reviewer,
                      detail={"branch_id":branch.id, "verification_notes":payload.verification_notes.strip(), "source":"business_submission"}))
    db.commit()
    return {"message":"Online service account and draft listing created. The listing is not yet public.", "branch_id":branch.id}


@router.post("/requests/{request_id}/publish")
def publish_registered_business(request_id: int, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    row = db.query(ProviderAccessRequest).filter(ProviderAccessRequest.id == request_id).with_for_update().first()
    if not row or row.status != "verified" or not row.branch_id:
        raise HTTPException(404, "Verified request not found")
    branch = db.get(Branch, row.branch_id)
    provider = db.get(Provider, branch.provider_id) if branch else None
    source = db.query(SourceObservation).filter(SourceObservation.branch_id == row.branch_id, SourceObservation.source_type == "business_registration", SourceObservation.review_status == "accepted").first()
    if not branch or not provider or not source or branch.status != "draft" or provider.status != "draft":
        raise HTTPException(409, "Only a verified, provider-submitted draft can be published here.")
    if provider.provider_type != "funeral_director" and provider.provider_type not in REGISTRATION_TO_DIRECTORY.values():
        raise HTTPException(409, "The public directory does not yet support this service category.")
    if provider.provider_type == "online_memorial":
        if not branch.website:
            raise HTTPException(409, "An online memorial service requires a website.")
        branch.status = "published"; provider.status = "published"
        db.add(AuditEvent(entity_type="branch", entity_id=branch.id, action="business_listing_published", actor=reviewer,
                          detail={"source":"business_registration", "request_id":row.id, "scope":"online"}))
        db.commit()
        return {"message":"The verified online service is now public.", "branch_id":branch.id}
    location = lookup_postcodes([branch.postcode]).get(branch.postcode)
    try:
        latitude, longitude = float(location["latitude"]), float(location["longitude"])
        if location.get("country") != "England" or not all(math.isfinite(v) for v in (latitude, longitude)) or not (49 <= latitude <= 61 and -9 <= longitude <= 2):
            raise ValueError("Invalid location")
    except (TypeError, ValueError, KeyError):
        raise HTTPException(409, "A verified English postcode location is required before publication.")
    branch.latitude, branch.longitude = latitude, longitude
    branch.status = "published"
    provider.status = "published"
    db.add(AuditEvent(entity_type="branch", entity_id=branch.id, action="business_listing_published", actor=reviewer,
                      detail={"source": "business_registration", "request_id": row.id, "location_source": "postcodes.io postcode centroid"}))
    db.commit()
    return {"message": "The verified business listing is now public.", "branch_id": branch.id}


@router.get("/my-listings")
def my_listings(account: BusinessAccount = Depends(current_account), db: Session = Depends(get_db)):
    rows = db.query(Branch).join(BusinessListingAccess, BusinessListingAccess.branch_id == Branch.id).filter(BusinessListingAccess.account_id == account.id).all()
    return {"items": [{"id": b.id, "name": b.branch_name, "town": b.town_city, "postcode": b.postcode, "status": b.status,
                       "telephone": b.telephone, "email": b.email, "website": b.website, "provider_type": b.provider.provider_type} for b in rows]}


@router.post("/logout")
def logout(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), account: BusinessAccount = Depends(current_account), db: Session = Depends(get_db)):
    token_hash = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    db.query(BusinessSession).filter(BusinessSession.account_id == account.id, BusinessSession.token_hash == token_hash).delete()
    db.commit()
    return {"message": "Signed out."}


def authorised_branch(branch_id: int, account: BusinessAccount, db: Session) -> Branch:
    branch = db.query(Branch).join(BusinessListingAccess, BusinessListingAccess.branch_id == Branch.id).filter(
        Branch.id == branch_id, BusinessListingAccess.account_id == account.id).first()
    if not branch:
        raise HTTPException(404, "Listing not found")
    return branch


class BranchContactUpdate(BaseModel):
    telephone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=254)
    website: str | None = Field(default=None, max_length=500)

    @field_validator("website")
    @classmethod
    def validate_site(cls, value):
        return AccessRequestInput.valid_website(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        return AccessRequestInput.valid_email(value.strip()) if value and value.strip() else None


@router.patch("/my-listings/{branch_id}/contact")
def update_contact(branch_id: int, payload: BranchContactUpdate, account: BusinessAccount = Depends(current_account), db: Session = Depends(get_db)):
    branch = authorised_branch(branch_id, account, db)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide at least one contact detail.")
    provider = db.get(Provider, branch.provider_id)
    if provider and provider.provider_type == "online_memorial" and "website" in changes and not changes["website"]:
        raise HTTPException(422, "An online memorial platform must have a website.")
    old = {key: getattr(branch, key) for key in changes}
    for key, value in changes.items():
        setattr(branch, key, value)
    db.add(AuditEvent(entity_type="branch", entity_id=branch.id, action="business_contact_updated", actor=f"business:{account.id}", detail={"before": old, "after": changes}))
    db.commit()
    return {"message": "Contact details updated."}


class BusinessPriceInput(BaseModel):
    service_category: str = Field(min_length=2, max_length=60, pattern=r"^[a-z_]+$")
    service_name: str = Field(min_length=2, max_length=240)
    fee_type: str = Field(pattern=r"^(package|item|third_party)$")
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    source_url: str = Field(min_length=8, max_length=1000)
    includes: list[str] = Field(default_factory=list, max_length=30)
    excludes: list[str] = Field(default_factory=list, max_length=30)
    replaces_price_id: int | None = Field(default=None, gt=0)

    @field_validator("source_url")
    @classmethod
    def validate_source(cls, value):
        checked = AccessRequestInput.valid_website(value)
        if not checked:
            raise ValueError("Enter a valid source URL")
        return checked


@router.post("/my-listings/{branch_id}/prices", status_code=201)
def submit_price(branch_id: int, payload: BusinessPriceInput, account: BusinessAccount = Depends(current_account), db: Session = Depends(get_db)):
    branch = authorised_branch(branch_id, account, db)
    if payload.replaces_price_id:
        previous = db.get(PricingEvidence, payload.replaces_price_id)
        if (not previous or previous.branch_id != branch.id or previous.provider_id != branch.provider_id
                or previous.review_status not in {"pending", "approved", "auto_approved"}
                or previous.service_category != payload.service_category or previous.fee_type != payload.fee_type):
            raise HTTPException(409, "The selected price cannot be replaced for this service and listing.")
    data = payload.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    row = PricingEvidence(provider_id=branch.provider_id, branch_id=branch.id, service_category=payload.service_category,
        service_name=payload.service_name.strip(), fee_type=payload.fee_type, amount=payload.amount, currency="GBP", price_basis="fixed",
        includes=payload.includes, excludes=payload.excludes, source_name=branch.branch_name, source_url=payload.source_url,
        source_rights_basis="Submitted by a verified business account for this branch.", evidence_sha256=digest,
        evidence_payload={"provenance": {"extraction_method": "business_submitted"}, "business_account_id": account.id,
                          "replaces_price_id": payload.replaces_price_id}, review_status="pending")
    db.add(row)
    db.flush()
    db.add(AuditEvent(entity_type="pricing_evidence", entity_id=row.id, action="business_submitted", actor=f"business:{account.id}", detail={"branch_id": branch.id}))
    db.commit()
    return {"id": row.id, "status": "pending", "message": "Price submitted for review; it is not yet public."}


@router.get("/my-listings/{branch_id}/prices")
def my_prices(branch_id: int, account: BusinessAccount = Depends(current_account), db: Session = Depends(get_db)):
    branch = authorised_branch(branch_id, account, db)
    rows = db.query(PricingEvidence).filter(PricingEvidence.branch_id == branch.id, PricingEvidence.provider_id == branch.provider_id,
                                            PricingEvidence.review_status.in_(("pending", "approved", "auto_approved"))).order_by(PricingEvidence.id.desc()).limit(200).all()
    return {"items": [{"id": row.id, "service_name": row.service_name, "service_category": row.service_category,
                        "fee_type": row.fee_type, "amount": str(row.amount), "status": row.review_status} for row in rows]}
