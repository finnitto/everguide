"""Conservative new-listing destination checks and draft-only insertion."""
from datetime import datetime, timezone
from difflib import SequenceMatcher
from decimal import Decimal
import math
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlsplit

from sqlalchemy import func, text
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl

from app.candidate_quality import (
    OVERTURE_CORE_SERVICE_CLASSES, OVERTURE_IMPORT_SERVICE_TYPES, classify_service, is_valid_uk_postcode,
    normalise_identity_name, normalise_postcode,
)
from app.models import AuditEvent, Branch, OvertureCandidate, PricingEvidence, Provider, ProviderAccessRequest, SourceObservation, SourcePermission
from app.overture_corrections import effective_overture_record, location_fingerprint
from app.council_venues import COUNCIL_VENUE_SOURCE, VENUE_TYPES, venue_name_key


class PricePermissionTransfer(BaseModel):
    source_url: HttpUrl
    source_domain: str = Field(min_length=1, max_length=255)
    permission_basis: str = Field(min_length=1, max_length=4000)
    permission_reference: str | None = Field(default=None, max_length=500)
    approved_by: str | None = Field(default=None, max_length=120)


class PriceApprovalTransfer(BaseModel):
    status: Literal["approved", "auto_approved"]
    reviewed_by: str = Field(min_length=1, max_length=120)
    reviewed_at: AwareDatetime
    review_notes: str | None = Field(default=None, max_length=10000)


class PublicationPostcode(BaseModel):
    country: str = Field(min_length=1, max_length=80)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class HandoffPostcode(PublicationPostcode):
    postcode: str = Field(min_length=4, max_length=12)


class PriceTransfer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_category: str = Field(min_length=1, max_length=60)
    service_name: str = Field(min_length=1, max_length=240)
    fee_type: str = Field(min_length=1, max_length=60)
    amount: Decimal = Field(ge=0)
    amount_upper: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="GBP", min_length=3, max_length=3)
    price_basis: str = Field(default="fixed", max_length=24)
    option_group_id: str | None = Field(default=None, max_length=64)
    option_group_name: str | None = Field(default=None, max_length=240)
    includes: list = Field(default_factory=list)
    excludes: list = Field(default_factory=list)
    applicability: dict = Field(default_factory=dict)
    source_name: str = Field(min_length=1, max_length=240)
    source_url: str = Field(min_length=1, max_length=1000)
    source_rights_basis: str = Field(min_length=1, max_length=4000)
    source_retrieved_at: datetime
    evidence_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-fA-F]{64}$")
    evidence_excerpt: str | None = Field(default=None, max_length=10000)
    evidence_payload: dict = Field(default_factory=dict)
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    expires_at: datetime | None = None
    permission: PricePermissionTransfer | None = None
    approval: PriceApprovalTransfer | None = None


class ApprovedFieldTransfer(BaseModel):
    value: str | float
    original_value: str | float | None
    source_url: HttpUrl
    reason: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)
    reviewed_at: datetime
    source_release: str | None = None
    source_observation_id: int | None = None


class ApprovedCorrectionsTransfer(BaseModel):
    revision: int = Field(ge=1)
    fields: dict[Literal["name", "address_line_1", "town_city", "postcode", "latitude", "longitude"], ApprovedFieldTransfer] = Field(min_length=1)


class LaptopPublicationTransfer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: int = Field(gt=0)
    checked_at: AwareDatetime


class PreparedListing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record: dict
    source_release: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}\.\d+$")
    first_party_evidence: dict
    prices: list[PriceTransfer] = Field(default_factory=list, max_length=500)
    approved_corrections: ApprovedCorrectionsTransfer | None = None
    laptop_publication: LaptopPublicationTransfer | None = None
    publication_postcode: HandoffPostcode | None = None


class CouncilSourceTransfer(BaseModel):
    url: HttpUrl
    excerpt: str = Field(min_length=1, max_length=10000)
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")


class PreparedCouncilVenue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["council_venue"]
    venue: dict


def council_handoff_identity(venue: dict) -> str:
    return location_fingerprint([
        str(venue.get("authority") or "").casefold(), venue_name_key(str(venue.get("name") or "")),
        normalise_identity_name(venue.get("address_line_1")), normalise_identity_name(venue.get("town_city")),
    ])


def insert_council_draft(db, payload: PreparedCouncilVenue, *, reviewer: str) -> dict:
    from fastapi import HTTPException
    from app.routers.council_venues import _matching_branch

    venue = payload.venue
    if any(not isinstance(venue.get(key), str) or not venue[key].strip() or len(venue[key]) > limit
           for key, limit in (("name", 240), ("address_line_1", 240), ("town_city", 120), ("authority", 253))):
        raise ValueError("Council venue identity and address are required")
    if not venue["authority"].casefold().endswith(".gov.uk"):
        raise ValueError("A verified local-authority domain is required")
    postcode = venue.get("postcode") or ""
    latitude, longitude = venue.get("latitude"), venue.get("longitude")
    if (not isinstance(postcode, str) or (postcode and not is_valid_uk_postcode(postcode))
            or not isinstance(latitude, (int, float)) or not 49 <= latitude <= 56
            or not isinstance(longitude, (int, float)) or not -7 <= longitude <= 3):
        raise ValueError("Invalid council venue location")
    services = venue.get("services")
    sources = venue.get("service_sources")
    if (not isinstance(services, dict) or not services or not isinstance(sources, dict)
            or set(services) != set(sources) or set(services) - set(VENUE_TYPES)
            or any(active is not True for active in services.values())):
        raise ValueError("Verified council service sources are required")
    location = CouncilSourceTransfer.model_validate(venue.get("location_source"))
    evidence = [location, *(CouncilSourceTransfer.model_validate(source) for source in sources.values())]
    if any(source.url.scheme != "https" or source.url.username or source.url.password for source in evidence):
        raise ValueError("Council evidence requires public HTTPS source URLs")

    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    _lock_destination_for_insert(db)
    identity = council_handoff_identity(venue)
    previous = db.query(SourceObservation).filter(
        SourceObservation.source_type == COUNCIL_VENUE_SOURCE,
        SourceObservation.observed_data["handoff_identity"].as_string() == identity,
    ).first()
    if previous:
        return {"status": "skip_existing_council_venue", "branch_id": previous.branch_id}
    try:
        branch, _ = _matching_branch(db, {**venue, "postcode": postcode})
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return {"status": "review", "reasons": ["possible_existing_council_venue"]}
    nearby = preview_destination(db, {**venue, "postcode": postcode})
    if branch or any(reason.startswith("possible_") for reason in nearby["reasons"]):
        return {"status": "review", "reasons": ["possible_existing_council_venue"]}

    category = next(category for category in VENUE_TYPES if category in services)
    website = str(location.url)
    provider = Provider(trading_name=venue["name"], display_name=venue["name"], provider_type=category, status="draft")
    branch = Branch(branch_name=venue["name"], address_line_1=venue["address_line_1"], town_city=venue["town_city"],
                    postcode=postcode, latitude=latitude, longitude=longitude, website=website[:500] or None, status="draft")
    provider.branches.append(branch)
    db.add(provider)
    db.flush()
    db.add(SourceObservation(provider_id=provider.id, branch_id=branch.id, source_type=COUNCIL_VENUE_SOURCE,
                            source_name=venue["authority"][:240], source_url=website[:1000], review_status="pending",
                            observed_data={"handoff_identity": identity, "venue": venue, "services": services}))
    db.add(AuditEvent(entity_type="branch", entity_id=branch.id, action="council_venue_handoff_imported",
                      actor=reviewer, detail={"handoff_identity": identity, "publication": "draft"}))
    return {"status": "inserted_draft", "branch_id": branch.id, "service_class": category}


def _lock_destination_for_insert(db):
    """Serialize duplicate checks with all concurrent destination table writes.

    Restrict production writes to PostgreSQL. SQLite is only used in tests.
    Locks are released at transaction end and also cover pending registrations.
    """
    if db.bind.dialect.name == "postgresql":
        db.execute(text("LOCK TABLE overture_candidates, providers, branches, provider_access_requests IN SHARE ROW EXCLUSIVE MODE"))
    elif db.bind.dialect.name != "sqlite":
        raise RuntimeError("Unsupported database for safe handoff")


def _similar_name(left: str, right: str) -> bool:
    a, b = normalise_identity_name(left), normalise_identity_name(right)
    return bool(a and b and (a == b or (min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.86)))


def preview_destination(db, raw: dict) -> dict:
    """Classify a single proposed Overture record against current destination data.

    `ready_for_further_checks` is not a publication decision or a reservation.
    Missing data, questionable category and possible duplicates fail closed.
    """
    gers_id = str(raw.get("gers_id") or "").strip()
    name = str(raw.get("name") or "").strip()
    postcode = normalise_postcode(raw.get("postcode"))
    category = classify_service(name=name, basic_category=raw.get("basic_category"),
                                taxonomy_primary=raw.get("taxonomy_primary"), include_related=True)
    reasons = []
    if not gers_id or len(gers_id) > 80 or not name or not is_valid_uk_postcode(raw.get("postcode")):
        reasons.append("missing_or_invalid_identity_or_postcode")
    if category not in OVERTURE_CORE_SERVICE_CLASSES:
        reasons.append("category_not_confirmed_in_scope")
    if gers_id and db.query(OvertureCandidate.id).filter_by(gers_id=gers_id).first():
        return {"status": "skip_existing_overture_id", "reasons": ["existing_overture_id"], "service_class": category}

    if name and postcode:
        for branch, provider in (db.query(Branch, Provider).join(Provider)
                .filter(func.replace(func.upper(Branch.postcode), " ", "") == postcode).all()):
            if _similar_name(name, branch.branch_name) or _similar_name(name, provider.trading_name):
                reasons.append("possible_existing_listing")
                break

    # A nearby branch with a slightly different postcode may still be the same
    # place. This is a conservative review signal, not an automatic merge.
    try:
        latitude, longitude = float(raw.get("latitude")), float(raw.get("longitude"))
        if not math.isfinite(latitude) or not math.isfinite(longitude):
            raise ValueError("non-finite coordinate")
        nearby = (db.query(Branch, Provider).join(Provider)
                  .filter(Branch.latitude.between(latitude - 0.01, latitude + 0.01),
                          Branch.longitude.between(longitude - 0.02, longitude + 0.02)).all())
        if any(_similar_name(name, branch.branch_name) or _similar_name(name, provider.trading_name)
               for branch, provider in nearby) and "possible_existing_listing" not in reasons:
            reasons.append("possible_existing_nearby_listing")
    except (TypeError, ValueError):
        pass

    # Pending business applications are meaningful even before a branch exists.
    # A request with no postcode but a similar name is held rather than assumed
    # to describe a different location.
    for request in db.query(ProviderAccessRequest).filter(ProviderAccessRequest.status == "pending").all():
        request_postcode = normalise_postcode(request.business_postcode)
        if _similar_name(name, request.business_name) and (not request_postcode or request_postcode == postcode):
            reasons.append("possible_pending_business_registration")
            break

    return {"status": "review" if reasons else "ready_for_further_checks",
            "reasons": reasons, "service_class": category}


def _source_domain(value):
    return (value or "").lower().removeprefix("www.")


def _price_source_is_in_domain(source_url, domain):
    host = _source_domain(urlsplit(str(source_url)).hostname)
    return bool(domain and (host == domain or host.endswith("." + domain)))


def _matching_price_permission(db, provider, candidate, evidence, price):
    from app.pricing_enrichment import OVERTURE_VERIFIED_PERMISSION_BASIS, _overture_source_permission

    claim = price.permission
    if not claim:
        return None
    domain = _source_domain(claim.source_domain)
    if (claim.source_url.scheme != "https" or claim.source_url.username or claim.source_url.password
            or not _price_source_is_in_domain(claim.source_url, domain)
            or not _price_source_is_in_domain(price.source_url, domain)):
        return None
    permissions = db.query(SourcePermission).filter_by(provider_id=provider.id).all()
    if any(permission.permission_status in {"blocked", "rejected"}
           and _price_source_is_in_domain(price.source_url, _source_domain(permission.source_domain))
           for permission in permissions):
        return None
    for permission in permissions:
        if (permission.permission_status == "approved" and _source_domain(permission.source_domain) == domain
                and HttpUrl(permission.source_url) == claim.source_url and permission.permission_basis == claim.permission_basis
                and permission.permission_reference == claim.permission_reference):
            return permission
    site = evidence.get("website_url")
    if (claim.approved_by == "system:overture_verified_website"
            and claim.permission_basis == OVERTURE_VERIFIED_PERMISSION_BASIS
            and claim.permission_reference is None and site
            and evidence.get("verification_status") == "reachable" and evidence.get("robots_allowed") is True
            and _source_domain(urlsplit(site).hostname) == domain
            and HttpUrl(site) == claim.source_url
            and not permissions):
        # Derive the destination permission from the same site and standing
        # policy, never from a laptop database ID or an imported manual grant.
        permission, blocked = _overture_source_permission(db, provider, candidate, site)
        return permission if not blocked else None
    return None


def _current_price(price, now):
    return all(value is None or (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value) >= now
               for value in (price.expires_at, price.effective_to))


def _transferred_price_values(provider, branch, candidate, price, permission, approval):
    from app.pricing_enrichment import _option_group_id

    values = price.model_dump(exclude={"approval", "permission"})
    raw_provenance = values["evidence_payload"].get("provenance")
    provenance = dict(raw_provenance) if isinstance(raw_provenance, dict) else {}
    verification = "verified" if approval and approval.status == "approved" else (
        "automatically_checked" if approval else "unverified")
    labels = {"verified": "Reviewed against the source", "automatically_checked": "Automatically checked",
              "unverified": "Awaiting price review"}
    provenance.update(overture_candidate_id=candidate.id, source_permission_id=permission.id if permission else None,
                      verification_status=verification, label=labels[verification])
    values["evidence_payload"] = {**values["evidence_payload"], "provenance": provenance,
                                  "handoff_permission_held": permission is None}
    values["applicability"] = {**values["applicability"], "overture_candidate_id": candidate.id}
    if price.option_group_name:
        values["option_group_id"] = _option_group_id(provider.id, branch.id, price.option_group_name)
    return {**values, "source_permission_id": permission.id if permission else None,
            "review_status": approval.status if approval else "pending",
            "reviewed_by": approval.reviewed_by if approval else None,
            "reviewed_at": approval.reviewed_at if approval else None,
            "review_notes": approval.review_notes if approval else None}


def _insert_transferred_prices(db, provider, branch, candidate, prices, evidence):
    now = datetime.now(timezone.utc)
    counts = {"price_count": 0, "prices_approved": 0, "prices_pending": 0, "prices_permission_held": 0}
    for price in prices:
        permission = _matching_price_permission(db, provider, candidate, evidence, price)
        approval = price.approval if permission and _current_price(price, now) else None
        values = _transferred_price_values(provider, branch, candidate, price, permission, approval)
        db.add(PricingEvidence(provider_id=provider.id, branch_id=branch.id, **values))
        counts["price_count"] += 1
        counts["prices_approved" if approval else "prices_pending"] += 1
        if not permission:
            counts["prices_permission_held"] += 1
    return counts


def _price_line_key(price):
    raw = (price.evidence_payload or {}).get("provenance")
    provenance = raw if isinstance(raw, dict) else {}
    return (
        price.source_url, price.evidence_sha256, price.service_name, price.service_category,
        price.fee_type, price.price_basis, price.currency, price.amount, price.amount_upper, price.option_group_name,
        price.evidence_excerpt, str(provenance.get("source_page_number")),
        location_fingerprint(price.includes or []), location_fingerprint(price.excludes or []),
    )


def transfer_approved_prices(db, candidate, provider, branch, prices, *, reviewer):
    """Promote exact pending evidence or insert a new permission-matched approved line."""
    from collections import Counter

    existing = db.query(PricingEvidence).filter_by(provider_id=provider.id, branch_id=branch.id).with_for_update().all()
    matches = {}
    for row in existing:
        matches.setdefault(_price_line_key(row), []).append(row)
    counts = Counter()
    evidence = candidate.first_party_evidence or {}
    now = datetime.now(timezone.utc)
    for price in prices:
        key = _price_line_key(price)
        siblings = matches.get(key, [])
        if any(row.review_status in {"approved", "auto_approved"} for row in siblings):
            counts["already_approved"] += 1
            continue
        if len(siblings) > 1 or any(row.review_status != "pending"
                                   or (row.evidence_payload or {}).get("superseded_by_price_id") for row in siblings):
            counts["existing_evidence_held"] += 1
            continue
        if not price.approval or not _current_price(price, now):
            counts["approval_or_expiry_held"] += 1
            continue
        permission = _matching_price_permission(db, provider, candidate, evidence, price)
        if not permission:
            counts["permission_held"] += 1
            continue
        values = _transferred_price_values(provider, branch, candidate, price, permission, price.approval)
        if siblings:
            row = siblings[0]
            for name, value in values.items():
                setattr(row, name, value)
            counts["approved_existing"] += 1
        else:
            row = PricingEvidence(provider_id=provider.id, branch_id=branch.id, **values)
            db.add(row)
            matches[key] = [row]
            counts["inserted_approved"] += 1
        db.flush()
        db.add(AuditEvent(entity_type="pricing_evidence", entity_id=row.id, action="laptop_price_approval_transferred",
                          actor=reviewer, detail={"candidate_id": candidate.id, "branch_id": branch.id,
                          "reviewed_by": price.approval.reviewed_by, "review_status": price.approval.status,
                          "source_permission_id": permission.id, "source_sha256": price.evidence_sha256}))
    return dict(counts)


def insert_prepared_draft(db, payload: PreparedListing, *, reviewer: str) -> dict:
    """Insert one new draft and evidence; caller commits or rolls back atomically.

    Existing records and accounts are never updated. This does not publish.
    The destination rechecks duplicates while holding table write locks.
    """
    _lock_destination_for_insert(db)
    corrections = None
    if payload.approved_corrections:
        fields = payload.approved_corrections.fields
        if ("latitude" in fields) != ("longitude" in fields):
            raise ValueError("A corrected point requires both coordinates")
        for field, entry in fields.items():
            if (entry.source_url.scheme != "https" or entry.source_url.username or entry.source_url.password
                    or entry.reviewed_at.utcoffset() is None
                    or (entry.source_release and entry.source_release != payload.source_release)):
                raise ValueError("Invalid approved correction provenance")
            if field in {"latitude", "longitude"}:
                if not isinstance(entry.value, float) or not math.isfinite(entry.value):
                    raise ValueError("Invalid corrected coordinate")
            elif not isinstance(entry.value, str) or not entry.value.strip():
                raise ValueError("Invalid corrected identity field")
        corrections = payload.approved_corrections.model_dump(mode="json")
    raw = effective_overture_record(SimpleNamespace(raw_data=payload.record, approved_corrections=corrections))
    decision = preview_destination(db, raw)
    if decision["status"] != "ready_for_further_checks":
        return decision
    address = str(raw.get("address_line_1") or raw.get("address") or "").strip()
    town = str(raw.get("town_city") or raw.get("town") or raw.get("locality") or "").strip()
    evidence = dict(payload.first_party_evidence)
    website = str(evidence.get("website_url") or "")
    parsed = urlsplit(website)
    try:
        latitude, longitude = float(raw.get("latitude")), float(raw.get("longitude"))
        valid_point = math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180
    except (TypeError, ValueError):
        valid_point = False
    verified_site = (evidence.get("verification_status") == "reachable" and evidence.get("robots_allowed") is True
                     and parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password)
    laptop_decision = payload.laptop_publication
    verified_without_site = False
    if (laptop_decision and decision["service_class"] == "funeral_director_candidate"
            and not website and not verified_site):
        from app.overture_approval import assess_overture_candidate
        from app.overture_tasks import _normalised_assessment_row

        assessment = assess_overture_candidate(
            _normalised_assessment_row(raw), first_party_evidence=evidence, geography_scope="england",
            point_in_england=evidence.get("point_in_scope"),
        )
        verified_without_site = (
            assessment["outcome"] == "auto_approved_eligible"
            and assessment["service_class"] == "funeral_director_candidate"
        )
    if (not address or not town or not valid_point or raw.get("geography_scope") != "england"
            or raw.get("source") != "Overture Places"
            or (raw.get("source_release") and raw.get("source_release") != payload.source_release)
            or not isinstance(raw.get("sources_json"), list) or not raw.get("sources_json")
            or evidence.get("point_in_scope") is not True
            or not (verified_site or verified_without_site)):
        return {"status": "review", "reasons": ["prepared_evidence_incomplete"], "service_class": decision["service_class"]}
    approval = evidence.get("enrichment_approval") or {}
    if not verified_without_site and (not isinstance(approval, dict)
            or approval.get("status") not in {"auto_approved", "approved_by_reviewer"}):
        return {"status": "review", "reasons": ["enrichment_not_approved"], "service_class": decision["service_class"]}
    for price in payload.prices:
        if price.amount_upper is not None and price.amount_upper < price.amount:
            raise ValueError("Price upper amount must not be less than the amount")
        source = urlsplit(price.source_url)
        if source.scheme != "https" or not source.hostname or source.username or source.password:
            raise ValueError("Price evidence requires an HTTPS source")

    service_class = decision["service_class"]
    name = str(raw["name"]).strip()[:240]
    provider = Provider(trading_name=name, display_name=name, website=website[:500] or None,
                        provider_type=OVERTURE_IMPORT_SERVICE_TYPES[service_class],
                        status="draft", verification_status="unverified", quality_status="unassessed")
    branch = Branch(branch_name=name, address_line_1=address[:240], town_city=town[:120],
                    postcode=str(raw["postcode"]).strip()[:12], telephone=str(raw.get("phone") or "")[:40] or None,
                    website=website[:500] or None, latitude=latitude, longitude=longitude,
                    status="draft", services=[])
    provider.branches.append(branch)
    db.add(provider); db.flush()
    observation = SourceObservation(provider_id=provider.id, branch_id=branch.id,
        source_type="overture_places", source_name="Overture Places",
        source_url="https://docs.overturemaps.org/guides/places/",
        observed_data={"gers_id": raw["gers_id"], "source_release": payload.source_release, "handoff": True,
                       "sources": raw.get("sources_json") or [], "record": payload.record,
                       **({"transferred_corrections": corrections} if corrections else {})}, review_status="pending")
    db.add(observation); db.flush()
    if verified_without_site:
        evidence["laptop_publication"] = laptop_decision.model_dump(mode="json")
    else:
        evidence["enrichment_approval"] = {**approval, "provider_id": provider.id, "branch_id": branch.id}
    # Local run IDs and terminal counters have no meaning in the destination.
    evidence.pop("pricing_enrichment", None)
    candidate = OvertureCandidate(gers_id=str(raw["gers_id"])[:80], source_release=payload.source_release,
        candidate_name=name, postcode=branch.postcode, status="enrichment_approved", outcome="enrichment_approved",
        raw_data=payload.record, approved_corrections=corrections, first_party_evidence=evidence,
        assessment={"outcome": "enrichment_approved", "service_class": service_class,
                    "publication_gate": {"status": "pending", "reason": "awaiting_publication_check", "source": "handoff"}},
        source_observation_id=observation.id, provider_id=provider.id, branch_id=branch.id,
        last_checked_at=datetime.now(timezone.utc))
    db.add(candidate); db.flush()
    price_counts = _insert_transferred_prices(db, provider, branch, candidate, payload.prices, evidence)
    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
        action="new_listing_handoff_imported", actor=reviewer,
        detail={"gers_id": candidate.gers_id, "source_release": payload.source_release,
                **price_counts, "publication": "draft",
                **({"laptop_publication": laptop_decision.model_dump(mode="json")} if verified_without_site else {}),
                **({"correction_revision": corrections["revision"]} if corrections else {})}))
    db.flush()
    return {"status": "inserted_draft", "candidate_id": candidate.id,
            **price_counts, "service_class": service_class}
