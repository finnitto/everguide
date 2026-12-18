from datetime import datetime, timezone, timedelta
import math
import re
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import case, or_, func, and_, not_, exists, select
from sqlalchemy.orm import Session, joinedload, aliased
from app.database import get_db
from app.config import settings
from app.council_venues import COUNCIL_VENUE_SOURCE, VENUE_TYPES
from app.identity_review_auth import require_identity_reviewer
from app.models import Provider, Branch, SourceObservation, AuditEvent, OvertureCandidate, PricingEvidence, SourcePermission, BusinessListingAccess
from app.pricing_enrichment import (
    queue_overture_candidate_for_pricing,
    dispatch_queued_price_enrichment, PRICE_PARSER_VERSION, SAFE_PDF_PARSER_VERSIONS,
)
from app.schemas import ProviderCreate, ProviderUpdate, ProviderOut, BranchInput, BranchOut, ObservationCreate, ObservationDecision
from app.matching import find_provider_matches, observation_duplicate_key
from app.candidate_quality import is_valid_uk_postcode, KNOWN_DIRECTORY_NAMES
from app.overture_publication import lookup_postcodes
from app.service_categories import SERVICE_CATEGORIES

router = APIRouter(prefix="/api/v1", tags=["directory"])
ALLOWED_PROVIDER_STATUSES = {"draft", "needs_review", "approved", "published", "suspended", "rejected"}
ALLOWED_BRANCH_STATUSES = {"draft", "published", "suspended"}


class BranchLocationReview(BaseModel):
    location_type: Literal["physical_branch", "head_office", "service_area", "unknown"]
    source_url: HttpUrl
    evidence_excerpt: str = Field(min_length=10, max_length=2000)
    review_notes: str = Field(min_length=10, max_length=2000)


@router.post("/providers/branches/{branch_id}/location-review", status_code=201)
def review_branch_location(branch_id: int, payload: BranchLocationReview,
                           reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Record a reviewer assessment without changing the source or publication state."""
    branch = db.get(Branch, branch_id)
    if not branch:
        raise HTTPException(404, "Branch not found")
    if len(payload.evidence_excerpt.strip()) < 10 or len(payload.review_notes.strip()) < 10:
        raise HTTPException(422, "Provide the evidence and a reason for the assessment.")
    observation = SourceObservation(provider_id=branch.provider_id, branch_id=branch.id,
        source_type="branch_location_review", source_name="Reviewer-assessed location evidence",
        source_url=str(payload.source_url), observed_data={"location_type": payload.location_type,
        "evidence_excerpt": payload.evidence_excerpt.strip()}, review_status="accepted", notes=payload.review_notes.strip())
    db.add(observation)
    db.flush()
    audit(db, "branch", branch.id, "location_type_reviewed", {"location_type": payload.location_type,
          "observation_id": observation.id}, actor=reviewer)
    db.commit()
    return {"branch_id": branch.id, "location_type": payload.location_type, "message": "Location review saved. Publication status is unchanged."}


def _branch_location_reviews(db: Session, branch_ids: list[int]) -> dict[int, dict]:
    if not branch_ids:
        return {}
    rows = (db.query(SourceObservation).filter(SourceObservation.branch_id.in_(branch_ids),
            SourceObservation.source_type == "branch_location_review", SourceObservation.review_status == "accepted")
            .order_by(SourceObservation.retrieved_at.desc(), SourceObservation.id.desc()).all())
    valid = {"physical_branch", "head_office", "service_area", "unknown"}
    result = {}
    for row in rows:
        kind = (row.observed_data or {}).get("location_type")
        if row.branch_id not in result and kind in valid:
            result[row.branch_id] = {"type": kind, "source_url": row.source_url, "reviewed_at": row.retrieved_at}
    return result

def audit(db, entity_type, entity_id, action, detail=None, *, actor: str):
    db.add(AuditEvent(entity_type=entity_type, entity_id=entity_id, action=action, detail=detail or {}, actor=actor))

def provider_dict(p):
    return {"id":p.id,"trading_name":p.trading_name,"display_name":p.display_name,"registered_name":p.registered_name,"website":p.website,"provider_type":p.provider_type,"status":p.status,"verification_status":p.verification_status,"quality_status":p.quality_status,"business_form":p.business_form,"notes":p.notes,"created_at":p.created_at,"updated_at":p.updated_at,"branches":[branch_dict(b) for b in p.branches]}

def branch_dict(b):
    return {"id":b.id,"provider_id":b.provider_id,"branch_name":b.branch_name,"address_line_1":b.address_line_1,"address_line_2":b.address_line_2,"town_city":b.town_city,"county":b.county,"postcode":b.postcode,"telephone":b.telephone,"email":b.email,"website":b.website,"latitude":b.latitude,"longitude":b.longitude,"services":b.services or [],"status":b.status}

@router.get("/dashboard", dependencies=[Depends(require_identity_reviewer)])
def dashboard(db: Session = Depends(get_db)):
    return {"providers":db.query(Provider).count(),"branches":db.query(Branch).count(),"published":db.query(Provider).filter(Provider.status=="published").count(),"needs_review":db.query(Provider).filter(Provider.status=="needs_review").count(),"draft":db.query(Provider).filter(Provider.status=="draft").count(),"observations_pending":db.query(SourceObservation).filter(SourceObservation.review_status=="pending").count()}

@router.get("/providers", dependencies=[Depends(require_identity_reviewer)])
def list_providers(q: str | None = None, status: str | None = None, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    query = db.query(Provider).options(joinedload(Provider.branches))
    if q:
        like=f"%{q.strip()}%"
        query=query.outerjoin(Branch).filter(or_(Provider.trading_name.ilike(like), Provider.registered_name.ilike(like), Branch.branch_name.ilike(like), Branch.town_city.ilike(like), Branch.postcode.ilike(like))).distinct()
    if status: query=query.filter(Provider.status==status)
    rows=query.order_by(Provider.trading_name).offset(offset).limit(limit).all()
    return {"items":[provider_dict(p) for p in rows],"count":query.count()}

@router.get("/providers/branches/location-worklist", dependencies=[Depends(require_identity_reviewer)])
def location_worklist(q: str | None = Query(None, max_length=120), branch_id: int | None = Query(None, ge=1),
                      limit: int = Query(12, ge=1, le=50), offset: int = Query(0, ge=0),
                      db: Session = Depends(get_db)):
    """Return a page of physical-service locations and the matching total."""
    base = db.query(Branch, Provider).join(Provider)
    if branch_id is not None:
        base = base.filter(Branch.id == branch_id)
    elif q and q.strip():
        term = f"%{q.strip()}%"
        base = base.filter(or_(Branch.branch_name.ilike(term), Branch.postcode.ilike(term),
                               Branch.town_city.ilike(term), Provider.trading_name.ilike(term)))
    else:
        last_type = (select(SourceObservation.observed_data["location_type"].as_string())
                     .where(SourceObservation.branch_id == Branch.id,
                            SourceObservation.source_type == "branch_location_review",
                            SourceObservation.review_status == "accepted")
                     .order_by(SourceObservation.retrieved_at.desc(), SourceObservation.id.desc())
                     .limit(1).correlate(Branch).scalar_subquery())
        base = base.filter(Branch.status == "published", Provider.status == "published",
                           Provider.provider_type != "online_memorial",
                           func.coalesce(last_type, "unknown") == "unknown")
    total = base.count()
    rows = base.order_by(Branch.branch_name, Branch.id).offset(offset).limit(limit).all()
    reviews = _branch_location_reviews(db, [branch.id for branch, _ in rows])
    return {"count": total, "offset": offset, "limit": limit, "items": [
        {"id": branch.id, "name": branch.branch_name, "provider": provider.trading_name,
         "address": ", ".join(part for part in (branch.address_line_1, branch.address_line_2,
                                               branch.town_city, branch.postcode) if part),
         "website": branch.website or provider.website, "review": reviews.get(branch.id)}
        for branch, provider in rows
    ]}


@router.post("/providers", status_code=410)
def create_provider(payload: ProviderCreate, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Retired: providers may only be created by the Overture publication service."""
    raise HTTPException(
        status_code=410,
        detail="Direct provider creation is disabled. Providers must originate from an eligible Overture candidate.",
    )

@router.get("/providers/{provider_id}", dependencies=[Depends(require_identity_reviewer)])
def get_provider(provider_id: int, db: Session = Depends(get_db)):
    p=db.query(Provider).options(joinedload(Provider.branches)).filter(Provider.id==provider_id).first()
    if not p: raise HTTPException(404,"Provider not found")
    return provider_dict(p)

@router.patch("/providers/{provider_id}")
def update_provider(provider_id: int, payload: ProviderUpdate, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    p=db.get(Provider,provider_id)
    if not p: raise HTTPException(404,"Provider not found")
    changes=payload.model_dump(exclude_unset=True)
    for k,v in changes.items(): setattr(p,k,v)
    audit(db,"provider",p.id,"updated",changes, actor=reviewer); db.commit(); db.refresh(p)
    return provider_dict(p)

@router.post("/providers/{provider_id}/branches", status_code=410)
def add_branch(provider_id: int, payload: BranchInput, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Retired: branches may only be created by the Overture publication service."""
    raise HTTPException(
        status_code=410,
        detail="Direct branch creation is disabled. Branches require an eligible Overture candidate and verified branch evidence.",
    )

@router.patch("/providers/{provider_id}/status")
def set_provider_status(provider_id: int, status: str, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    if status not in ALLOWED_PROVIDER_STATUSES: raise HTTPException(400,"Invalid provider status")
    if status == "published":
        raise HTTPException(
            status_code=409,
            detail="Direct publication is disabled. Publication is controlled exclusively by the Overture approval service.",
        )
    p=db.get(Provider,provider_id)
    if not p: raise HTTPException(404,"Provider not found")
    p.status=status
    queued_candidates = 0
    queued_candidate_ids = []
    if status == "approved":
        # Manual provider approval is a price-enrichment trigger for every
        # Overture location already linked to this provider. It does not publish.
        candidates = db.query(OvertureCandidate).filter(
            OvertureCandidate.provider_id == p.id
        ).order_by(OvertureCandidate.id.asc()).all()
        for candidate in candidates:
            if queue_overture_candidate_for_pricing(
                db,
                candidate,
                trigger="manual_approval",
                requested_by=reviewer,
            ):
                queued_candidates += 1
                queued_candidate_ids.append(candidate.id)
        db.add(AuditEvent(
            entity_type="provider",
            entity_id=p.id,
            action="manual_approval_pricing_enrichment_requested",
            detail={"linked_overture_candidates": len(candidates),
                    "newly_queued_candidates": queued_candidates},
            actor=reviewer,
        ))
    if status=="published":
        p.verification_status="approved"
        for branch in p.branches:
            if branch.status == "draft": branch.status = "published"
    audit(db,"provider",p.id,"status_changed",{"status":status}, actor=reviewer)
    db.commit()
    pricing_tasks_dispatched = dispatch_queued_price_enrichment(queued_candidate_ids)
    return {"id":p.id,"status":p.status,
            "pricing_enrichment_candidates_queued":queued_candidates,
            "pricing_enrichment_tasks_dispatched":pricing_tasks_dispatched}

@router.post("/observations", status_code=201)
def create_observation(
    payload: ObservationCreate,
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    if payload.provider_id and not db.get(Provider,payload.provider_id): raise HTTPException(404,"Provider not found")
    if payload.branch_id and not db.get(Branch,payload.branch_id): raise HTTPException(404,"Branch not found")
    o=SourceObservation(**payload.model_dump()); db.add(o); db.flush(); audit(db,"observation",o.id,"captured",{"source_name":o.source_name}, actor=reviewer); db.commit(); db.refresh(o)
    return observation_dict(o)

def observation_dict(o):
    return {"id":o.id,"provider_id":o.provider_id,"branch_id":o.branch_id,"source_type":o.source_type,"source_name":o.source_name,"source_url":o.source_url,"retrieved_at":o.retrieved_at,"confidence":o.confidence,"observed_data":o.observed_data,"review_status":o.review_status,"notes":o.notes}

@router.get("/observations", dependencies=[Depends(require_identity_reviewer)])
def list_observations(review_status: str | None = None, db: Session = Depends(get_db)):
    q=db.query(SourceObservation)
    if review_status: q=q.filter(SourceObservation.review_status==review_status)
    return {"items":[observation_dict(o) for o in q.order_by(SourceObservation.retrieved_at.desc()).limit(200).all()]}

@router.patch("/observations/{observation_id}")
def decide_observation(observation_id: int, payload: ObservationDecision, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    if payload.review_status not in {"accepted", "rejected", "pending"}:
        raise HTTPException(400, "Invalid review status")
    o = db.get(SourceObservation, observation_id)
    if not o:
        raise HTTPException(404, "Observation not found")
    if payload.provider_id is not None and not db.get(Provider, payload.provider_id):
        raise HTTPException(404, "Provider not found")
    if payload.branch_id is not None:
        branch = db.get(Branch, payload.branch_id)
        if not branch:
            raise HTTPException(404, "Branch not found")
        if payload.provider_id is not None and branch.provider_id != payload.provider_id:
            raise HTTPException(400, "Selected branch does not belong to the selected provider")
        o.provider_id = branch.provider_id
    elif payload.provider_id is not None:
        o.provider_id = payload.provider_id
        if o.branch_id is not None:
            existing_branch = db.get(Branch, o.branch_id)
            if existing_branch and existing_branch.provider_id != payload.provider_id:
                o.branch_id = None
    if payload.branch_id is not None:
        o.branch_id = payload.branch_id
    o.review_status = payload.review_status
    o.notes = payload.notes or o.notes
    audit(db, "observation", o.id, "reviewed", {
        "review_status": o.review_status, "provider_id": o.provider_id,
        "branch_id": o.branch_id
    }, actor=reviewer)
    db.commit()
    db.refresh(o)
    return observation_dict(o)


@router.get("/matching/summary", dependencies=[Depends(require_identity_reviewer)])
def matching_summary(db: Session = Depends(get_db)):
    observations = db.query(SourceObservation).filter(SourceObservation.review_status == "pending").all()
    providers = db.query(Provider).options(joinedload(Provider.branches)).all()
    matchable = 0
    needs_enrichment = 0
    strong = 0
    possible = 0
    no_candidate = 0
    duplicate_keys = {}
    for observation in observations:
        result = find_provider_matches(observation, providers)
        if result["matchable"]:
            matchable += 1
            if result["match_state"] == "strong_candidate": strong += 1
            elif result["match_state"] == "possible_candidate": possible += 1
            else: no_candidate += 1
        else:
            needs_enrichment += 1
        key = observation_duplicate_key(observation)
        if key:
            duplicate_keys.setdefault(key, []).append(observation.id)
    duplicate_groups = [ids for ids in duplicate_keys.values() if len(ids) > 1]
    return {"pending": len(observations), "matchable": matchable,
            "needs_enrichment": needs_enrichment, "strong_candidates": strong,
            "possible_candidates": possible, "no_candidate": no_candidate,
            "duplicate_groups": len(duplicate_groups),
            "duplicate_observations": sum(len(ids) for ids in duplicate_groups)}


@router.get("/matching/queue", dependencies=[Depends(require_identity_reviewer)])
def matching_queue(limit: int = Query(100, ge=1, le=250), offset: int = Query(0, ge=0),
                   db: Session = Depends(get_db)):
    total = db.query(SourceObservation).filter(SourceObservation.review_status == "pending").count()
    observations = (db.query(SourceObservation)
        .filter(SourceObservation.review_status == "pending")
        .order_by(SourceObservation.retrieved_at.desc())
        .offset(offset).limit(limit).all())
    providers = db.query(Provider).options(joinedload(Provider.branches)).all()
    duplicate_counts = {}
    for observation in db.query(SourceObservation).all():
        key = observation_duplicate_key(observation)
        if key:
            duplicate_counts[key] = duplicate_counts.get(key, 0) + 1
    items = []
    for observation in observations:
        result = find_provider_matches(observation, providers)
        key = observation_duplicate_key(observation)
        items.append({**observation_dict(observation), **result,
                      "possible_duplicate": bool(key and duplicate_counts.get(key, 0) > 1)})
    return {"items": items, "count": total, "limit": limit, "offset": offset}

def _public_price_rows(db: Session, provider: Provider, branch: Branch) -> list[dict]:
    now = datetime.now(timezone.utc)
    rows = (
        db.query(PricingEvidence)
        .outerjoin(SourcePermission, SourcePermission.id == PricingEvidence.source_permission_id)
        .filter(
            or_(PricingEvidence.source_permission_id.is_(None), SourcePermission.permission_status == "approved"),
            PricingEvidence.provider_id == provider.id,
            or_(PricingEvidence.branch_id == branch.id, PricingEvidence.branch_id.is_(None)),
            PricingEvidence.review_status.in_(("pending", "approved", "auto_approved")),
            or_(PricingEvidence.expires_at.is_(None), PricingEvidence.expires_at >= now),
            or_(PricingEvidence.effective_to.is_(None), PricingEvidence.effective_to >= now),
        )
        .order_by(
            case((PricingEvidence.review_status.in_(("approved", "auto_approved")), 0), else_=1),
            case((PricingEvidence.fee_type == "package", 0), else_=1),
            case((PricingEvidence.service_category.in_(("attended_funeral", "unattended_funeral",
                                                         "unattended_cremation", "unattended_burial")), 0), else_=1),
            PricingEvidence.service_category.asc(), PricingEvidence.service_name.asc(),
            PricingEvidence.source_retrieved_at.desc(), PricingEvidence.id.desc(),
        )
        # Filtering and exact duplicate suppression happen below. Fetch extra
        # rows so hidden submissions cannot consume the entire display limit.
        .limit(200)
        .all()
    )
    result = []
    seen = set()
    for row in rows:
        if provider.provider_type != "funeral_director" and (row.review_status != "approved" or row.service_category != "additional_product_service"):
            continue
        payload = dict(row.evidence_payload or {})
        if payload.get("handoff_permission_held") and row.source_permission_id is None:
            continue
        provenance = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
        extraction_method = provenance.get("extraction_method", "manual")
        if row.review_status == 'pending' and extraction_method == 'deterministic_rules':
            # Generic prose or bare exclusions are not a usable price for a
            # specific funeral service, even if a page contains a GBP amount.
            name = (row.service_name or '').strip()
            quote = row.evidence_excerpt or ''
            if (row.service_category == 'other'
                    or re.match(r'^(?:from\s+)?(?:excludes?|includes?)\b', name, re.I)
                    or re.search(r'\b(?:charity|fundrais(?:ing|er)|donation|warm home discount)\b|\baverage\b.{0,70}\bcost\b', quote, re.I)):
                continue
        # Zero can be a genuine free item, but old extracts also contain
        # malformed values. Require review before presenting it as free.
        if row.review_status == "pending" and extraction_method == "deterministic_rules" and row.amount == 0:
            continue
        # Earlier HTML parsing treated any "from" in descriptive prose as a
        # starting-price marker, e.g. "procession from home £2,999".
        if (row.review_status == "pending" and extraction_method == "deterministic_rules"
                and provenance.get("source_format") == "html" and row.price_basis == "from"
                and provenance.get("parser_version") != PRICE_PARSER_VERSION
                and not re.search(r"\bfrom\s*£\s*[\d,]", row.evidence_excerpt or "", re.I)):
            continue
        # Old flattened website excerpts can combine different package prices,
        # so their amount cannot reliably be associated with the named service.
        if (row.review_status == "pending" and extraction_method == "deterministic_rules"
                and provenance.get("source_format") == "html"
                and provenance.get("parser_version") == "deterministic-price-parser-v1"
                and len(re.findall(r"£\s*\d[\d,]*(?:\.\d{1,2})?", row.evidence_excerpt or "")) > 1):
            continue
        if (row.review_status == "pending" and extraction_method == "deterministic_rules"
                and re.match(r"^at\s+a\s+glance\b", row.service_name or "", re.I)
                and len(re.findall(r"\b(?:funeral|cremation|burial)\b", row.service_name or "", re.I)) >= 2):
            continue
        # Earlier unreviewed PDF parses can contain truncated amounts or
        # crossed columns. Keep them for audit/review, but do not show them to
        # families until refreshed by the corrected parser or reviewed.
        if (row.review_status == "pending" and extraction_method == "deterministic_rules"
                and (provenance.get("source_format") == "pdf" or urllib.parse.urlsplit(row.source_url or "").path.lower().endswith(".pdf"))
                and provenance.get("parser_version") not in SAFE_PDF_PARSER_VERSIONS):
            continue
        retrieved = row.source_retrieved_at
        if retrieved and retrieved.tzinfo is None:
            retrieved = retrieved.replace(tzinfo=timezone.utc)
        # Unreviewed extraction should not remain indefinitely visible as a
        # current price. Reviewed prices retain their separate expiry rules.
        if row.review_status == "pending" and extraction_method == "deterministic_rules" and (not retrieved or retrieved < now - timedelta(days=180)):
            continue
        if row.review_status == "auto_approved":
            verification_status = "automatically_checked"
            verification_label = "Automatically checked · Not reviewed by a person"
        elif row.review_status == "approved":
            verification_status = "verified"
            verification_label = "Reviewed against the source"
        elif extraction_method == "deterministic_rules":
            verification_status = "unverified"
            verification_label = "Rule-extracted · Not verified"
        else:
            # Manually captured but unreviewed prices are not shown publicly.
            continue
        # Collapse only indistinguishable rows from the same page and option;
        # preserve the underlying evidence and any different source quotation.
        key = (row.service_category, row.service_name, row.fee_type, str(row.amount),
               str(row.amount_upper), row.price_basis, row.option_group_name,
               row.source_url, provenance.get("source_page_number"), row.evidence_excerpt,
               json.dumps(row.includes or [], sort_keys=True), json.dumps(row.excludes or [], sort_keys=True),
               verification_status)
        if key in seen:
            continue
        seen.add(key)
        result.append({
            "id": row.id,
            "service_category": row.service_category,
            "service_name": row.service_name,
            "option_group_id": row.option_group_id,
            "option_group_name": row.option_group_name,
            "fee_type": row.fee_type,
            "amount": str(row.amount),
            "amount_upper": str(row.amount_upper) if row.amount_upper is not None else None,
            "currency": row.currency,
            "price_basis": row.price_basis,
            "includes": row.includes or [],
            "excludes": row.excludes or [],
            "source_name": row.source_name,
            "source_url": row.source_url,
            "source_retrieved_at": row.source_retrieved_at,
            "verification_status": verification_status,
            "verification_label": verification_label,
            "extraction_method": extraction_method,
            "parser_version": provenance.get("parser_version"),
            "source_format": provenance.get("source_format", "html"),
            "source_page_number": provenance.get("source_page_number"),
        })
        if len(result) >= 30:
            break
    return result


def _resolve_search_centre(query: str) -> tuple[dict, str]:
    """Resolve a postcode or an unambiguous settlement; never guess a town."""
    value = " ".join(query.strip().split())
    if is_valid_uk_postcode(value):
        postcode = value.upper()
        found = lookup_postcodes([postcode]).get(postcode)
        if not found:
            raise HTTPException(503, "The postcode could not be located, or the lookup service is unavailable. Try again or use text search.")
        return found, postcode
    # A postcode district has its own approximate centre; it is not a town name.
    if re.fullmatch(r"[A-Z]{1,2}[0-9][A-Z0-9]?", value.upper().replace(" ", "")):
        district = value.upper().replace(" ", "")
        request = urllib.request.Request("https://api.postcodes.io/outcodes/" + urllib.parse.quote(district), headers={"Accept": "application/json", "User-Agent": "Waylanta directory search"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                data = json.loads(response.read())
            result = data.get("result") if isinstance(data, dict) and data.get("status") == 200 else None
            if not isinstance(result, dict) or not result.get("latitude") or result.get("longitude") is None:
                raise ValueError("invalid postcode district")
            result["location_source"] = "postcodes.io / ONS Postcode Directory"
            return result, f"{district} postcode district centre (approximate)"
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise HTTPException(404, "Postcode district not found. Check it or enter a full postcode.")
            raise HTTPException(503, "Location lookup is unavailable. Try again or use text search.")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
            raise HTTPException(503, "Location lookup is unavailable. Try again or use text search.")
    url = "https://api.postcodes.io/places?" + urllib.parse.urlencode({"q": value, "limit": 100})
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Everguide directory search"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read())
        rows = data.get("result") if isinstance(data, dict) and data.get("status") == 200 else None
        if not isinstance(rows, list):
            raise ValueError("invalid response")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
        raise HTTPException(503, "Location lookup is unavailable. Try again or use text search.")
    settlement_types = {"city", "town", "village", "hamlet", "suburban area"}
    matches = [r for r in rows if isinstance(r, dict) and str(r.get("name_1") or "").casefold() == value.casefold()
               and str(r.get("local_type") or "").casefold() in settlement_types and r.get("country") == "England"
               and r.get("latitude") is not None and r.get("longitude") is not None]
    # Prefer a unique town or city over a smaller homonymous hamlet or suburb.
    major = [r for r in matches if str(r.get("local_type") or "").casefold() in {"city", "town"}]
    if len(major) == 1:
        matches = major
    if len(matches) > 1:
        raise HTTPException(409, "More than one location has that name. Enter a full postcode to choose the right area.")
    if not matches:
        # OS Open Names does not include administrative areas such as Thurrock.
        # Only accept an exact English administrative boundary, never a nearby settlement.
        params = urllib.parse.urlencode({"q": f"{value}, England, UK", "format": "jsonv2", "addressdetails": 1, "limit": 10})
        request = urllib.request.Request("https://nominatim.openstreetmap.org/search?" + params, headers={"Accept": "application/json", "User-Agent": "WaylantaDirectory/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                areas = json.loads(response.read())
            if not isinstance(areas, list):
                raise ValueError("invalid response")
            areas = [r for r in areas if isinstance(r, dict) and str(r.get("name") or "").casefold() == value.casefold()
                     and r.get("category") == "boundary" and r.get("type") == "administrative"
                     and (r.get("address") or {}).get("state") == "England" and (r.get("address") or {}).get("country_code") == "gb"]
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
            raise HTTPException(503, "Location lookup is unavailable. Try again or use text search.")
        if len(areas) > 1:
            raise HTTPException(409, "More than one area has that name. Enter a full postcode to choose the right area.")
        if not areas:
            raise HTTPException(404, "Location not found. Try a full postcode or text search.")
        area = areas[0]
        return {"latitude": area.get("lat"), "longitude": area.get("lon"), "location_source": "OpenStreetMap / Nominatim"}, f"{value} area centre (approximate)"
    match = matches[0]
    return match, ", ".join(filter(None, [match.get("name_1"), match.get("county_unitary")]))


def _listing_provenance(db: Session, branch_ids: list[int]) -> dict[int, dict]:
    """Describe the linked listing source; this is not a quality inspection."""
    if not branch_ids:
        return {}
    candidates = (db.query(OvertureCandidate)
                  .filter(OvertureCandidate.branch_id.in_(branch_ids))
                  .order_by(OvertureCandidate.last_checked_at.desc().nullslast(), OvertureCandidate.id.desc()).all())
    result = {}
    for candidate in candidates:
        if candidate.branch_id not in result:
            result[candidate.branch_id] = {
                "listing_source": "Overture Places",
                "source_release": candidate.source_release,
                "candidate_last_checked_at": candidate.last_checked_at,
                "provider_assessment": "not_independently_assessed",
            }
    registrations = (db.query(SourceObservation).filter(SourceObservation.branch_id.in_(branch_ids),
                     SourceObservation.source_type == "business_registration", SourceObservation.review_status == "accepted").all())
    for registration in registrations:
        if registration.branch_id not in result:
            result[registration.branch_id] = {"listing_source": "Business registration", "source_release": None,
                "candidate_last_checked_at": None, "provider_assessment": "not_independently_assessed"}
    council_rows = (db.query(SourceObservation).filter(SourceObservation.branch_id.in_(branch_ids),
                    SourceObservation.source_type == COUNCIL_VENUE_SOURCE,
                    SourceObservation.review_status == "accepted").order_by(SourceObservation.id).all())
    for observation in council_rows:
        venue = observation.observed_data["venue"]
        result[observation.branch_id] = {
            "listing_source": "Local authority", "source_url": observation.source_url, "source_release": None,
            "candidate_last_checked_at": observation.retrieved_at, "provider_assessment": "not_independently_assessed",
            "location_source": venue["point_source"], "confirmed_services": list(venue["services"]),
        }
    return result


def _obvious_non_director_filter():
    """Hide clearly misclassified names from the funeral-director directory.

    This is a read-side safeguard for already-published records. It does not
    reclassify or delete the source record and is deliberately narrow.
    """
    name = func.lower(Branch.branch_name)
    explicit_director = or_(name.like("%funeral director%"), name.like("%funeral service%"),
                            name.like("%funeral care%"), name.like("%funeralcare%"), name.like("%undertaker%"))
    return not_(or_(and_(name.like("%graveyard%"), not_(explicit_director)),
                    and_(name.like("%funeral flowers%"), not_(explicit_director)),
                    name.in_(["crossroads care staffordshire", "countess of huntingdon's chapel"]),
                    name == "funeral director insurance", name.in_(sorted(KNOWN_DIRECTORY_NAMES))))


def _human_service_filter():
    """Hide names with explicit animal cremation/burial signals from public results."""
    name = func.lower(Branch.branch_name)
    animal = or_(*(name.like(pattern) for pattern in ("% pet %", "pet %", "% pets %", "pets %", "% animal %", "animal %")))
    disposition = or_(*(name.like(f"%{word}%") for word in ("cremat", "funeral", "burial", "cemeter")))
    generic_name = func.lower(func.trim(Branch.branch_name)).in_(
        ("cemetery", "graveyard", "crematorium", "burial ground", "funeral directors", "funeral director")
    )
    filters = [not_(and_(animal, disposition)), not_(generic_name)]
    if settings.new_listing_workflow_enabled:
        corroborated = exists().where(OvertureCandidate.branch_id == Branch.id,
            or_(OvertureCandidate.first_party_evidence["identity_evidence_status"].as_string() == "matched",
                OvertureCandidate.first_party_evidence["independent_place_identity"]["status"].as_string() == "matched"))
        registered = exists().where(SourceObservation.branch_id == Branch.id,
            SourceObservation.source_type == "business_registration", SourceObservation.review_status == "accepted")
        claimed = exists().where(BusinessListingAccess.branch_id == Branch.id)
        filters.append(or_(~Provider.provider_type.in_(("cemetery", "crematorium", "woodland_burial")),
                           corroborated, registered, claimed, _council_service()))
    return and_(*filters)


def _combined_cemetery_crematorium():
    """A name explicitly containing both identifies a dual-service site."""
    name = func.lower(Branch.branch_name)
    burial = or_(name.like("%cemetery%"), name.like("%cemeteries%"))
    cremation = or_(name.like("%crematorium%"), name.like("%crematoria%"))
    return and_(burial, cremation, not_(name.like("%institute%")), not_(name.like("%association%")))


def _verified_woodland_burial():
    """Recognise separately reviewed service evidence without guessing from a place name."""
    return exists().where(SourceObservation.branch_id == Branch.id,
                          SourceObservation.source_type == "verified_woodland_burial",
                          SourceObservation.review_status == "accepted",
                          SourceObservation.source_url.is_not(None))


def _council_service(category=None):
    observation = aliased(SourceObservation)
    latest = (select(func.max(observation.id)).where(observation.branch_id == Branch.id,
              observation.source_type == COUNCIL_VENUE_SOURCE, observation.review_status == "accepted")
              .correlate(Branch).scalar_subquery())
    clause = exists().where(observation.id == latest)
    if category:
        clause = clause.where(observation.observed_data["services"][category].as_boolean().is_(True))
    return clause


def _venue_category_filter(category):
    legacy = Provider.provider_type == category
    if category == "woodland_burial":
        name = func.lower(Branch.branch_name)
        explicit = or_(*(name.like(f"%{term}%") for term in (
            "woodland burial", "woodlands burial", "woodland cemetery", "natural burial", "green burial",
        )))
        legacy = or_(legacy, and_(Provider.provider_type == "cemetery", or_(explicit, _verified_woodland_burial())))
    elif category == "crematorium":
        legacy = or_(legacy, and_(Provider.provider_type == "cemetery", _combined_cemetery_crematorium()))
    return or_(_council_service(category), and_(not_(_council_service()), legacy))


def _service_source_policy():
    """Core places may be imported; other services require verified participation."""
    registered = exists().where(SourceObservation.branch_id == Branch.id,
        SourceObservation.source_type == "business_registration", SourceObservation.review_status == "accepted")
    claimed = exists().where(BusinessListingAccess.branch_id == Branch.id)
    return or_(Provider.provider_type.in_(("funeral_director", "direct_cremation", "repatriation", "cemetery", "crematorium", "woodland_burial")),
               registered, claimed)


@router.get("/directory/search")
def public_search(q: str = Query(min_length=2), limit: int = 50,
                  offset: int = 0, radius_miles: float | None = None,
                  sort: str = "distance", category: str = "funeral_director", db: Session = Depends(get_db)):
    if not 1 <= limit <= 100 or offset < 0 or (radius_miles is not None and not 0 < radius_miles <= 100):
        raise HTTPException(422, "Invalid search limit, offset or radius")
    if category != "funeral_director" and category not in SERVICE_CATEGORIES:
        raise HTTPException(422, "Unsupported service category")
    if category == "online_memorial":
        raise HTTPException(422, "Online memorial services are not searched by location")
    query = db.query(Branch, Provider).join(Provider).filter(
        Provider.status == "published", Branch.status == "published", _service_source_policy(), _human_service_filter())
    if category in VENUE_TYPES:
        query = query.filter(_venue_category_filter(category))
    else:
        query = query.filter(Provider.provider_type == category)
    if category == "funeral_director":
        query = query.filter(_obvious_non_director_filter())
    if sort not in {"distance", "name"}:
        raise HTTPException(400, "Unknown sort order")
    location = None
    if radius_miles is not None:
        found, location_label = _resolve_search_centre(q)
        try:
            lat, lon = float(found["latitude"]), float(found["longitude"])
            if not all(math.isfinite(value) for value in (lat, lon)) or not (49 <= lat <= 61 and -9 <= lon <= 2):
                raise ValueError("invalid coordinates")
        except (TypeError, KeyError, ValueError):
            raise HTTPException(503, "The postcode could not be located, or the lookup service is unavailable. Try again or use text search.")
        location = {"label": location_label, "source": found.get("location_source") or ("postcodes.io / ONS Postcode Directory" if is_valid_uk_postcode(q) else "postcodes.io / OS Open Names"), "latitude": lat, "longitude": lon, "radius_miles": radius_miles}
        lat_delta = radius_miles / 68.5
        lon_delta = radius_miles / (68.5 * max(.1, math.cos(math.radians(lat))))
        candidates = query.filter(Branch.latitude.between(lat-lat_delta, lat+lat_delta),
                                  Branch.longitude.between(lon-lon_delta, lon+lon_delta)).all()
        ranked = []
        for branch, provider in candidates:
            lat2, lon2 = math.radians(branch.latitude), math.radians(branch.longitude)
            dlat, dlon = lat2-math.radians(lat), lon2-math.radians(lon)
            a = math.sin(dlat/2)**2 + math.cos(math.radians(lat))*math.cos(lat2)*math.sin(dlon/2)**2
            distance = 3958.7613 * 2 * math.asin(min(1, math.sqrt(a)))
            if distance <= radius_miles:
                ranked.append((branch, provider, distance))
        ranked.sort(key=(lambda x: (x[1].trading_name.casefold(), x[0].id)) if sort == "name" else (lambda x: (x[2], x[0].id)))
        total = len(ranked)
        rows = ranked[offset:offset+limit]
    else:
        like = f"%{q.strip()}%"
        query = query.filter(or_(Provider.trading_name.ilike(like), Branch.branch_name.ilike(like),
                                 Branch.town_city.ilike(like), Branch.postcode.ilike(like)))
        total = query.count()
        rows = [(branch, provider, None) for branch, provider in query.order_by(Branch.town_city, Provider.trading_name, Branch.id).offset(offset).limit(limit).all()]
    provenance = _listing_provenance(db, [branch.id for branch, _provider, _distance in rows])
    location_reviews = _branch_location_reviews(db, [branch.id for branch, _provider, _distance in rows])
    items = []
    for branch, provider, distance in rows:
        items.append({
            "provider_name": provider.display_name or provider.trading_name,
            "provider_business_name": provider.trading_name,
            "service_category": category,
            "provider_id": provider.id,
            **branch_dict(branch),
            "listing_provenance": provenance.get(branch.id),
            "location_review": location_reviews.get(branch.id),
            "distance_miles": round(distance, 2) if distance is not None else None,
            "prices": _public_price_rows(db, provider, branch),
        })
    return {"items": items, "count": len(items), "total": total, "limit": limit, "offset": offset, "search_location": location}


@router.get("/directory/services/categories")
def public_service_categories(db: Session = Depends(get_db)):
    # Use exactly the same visibility policy as directory search. Counts refer
    # to published branches, not all businesses or nationwide coverage.
    rows = (db.query(Provider.provider_type, func.count(Branch.id)).join(Branch)
            .filter(Provider.status == "published", Branch.status == "published", _service_source_policy(), _human_service_filter())
            .group_by(Provider.provider_type).all())
    counts = dict(rows)
    for category in VENUE_TYPES:
        counts[category] = (db.query(func.count(Branch.id)).join(Provider)
            .filter(Provider.status == "published", Branch.status == "published", _service_source_policy(),
                    _human_service_filter(), _venue_category_filter(category)).scalar() or 0)
    return {"items": [{"id": key, "label": value, "search_scope": "online" if key == "online_memorial" else "local",
                       "published_count": int(counts.get(key, 0))} for key, value in SERVICE_CATEGORIES.items()]}


def public_cemetery_inventory(db: Session):
    rows = (db.query(Branch.id, Branch.branch_name, Branch.town_city, Branch.postcode).join(Provider)
            .filter(Provider.status == "published", Branch.status == "published", _service_source_policy(),
                    _human_service_filter(), _venue_category_filter("cemetery"))
            .order_by(Branch.branch_name, Branch.id).all())
    provenance = _listing_provenance(db, [row.id for row in rows])
    items = []
    for row in rows:
        source = provenance.get(row.id, {})
        items.append({"id": row.id, "name": row.branch_name, "town": row.town_city, "postcode": row.postcode,
                      "source": source.get("listing_source", "Other directory source"),
                      "source_url": source.get("source_url"), "location_source": source.get("location_source")})
    return items


@router.get("/directory/services/online")
def public_online_services(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    query = (db.query(Branch, Provider).join(Provider).filter(Branch.status == "published", Provider.status == "published",
             Provider.provider_type == "online_memorial", _service_source_policy()))
    total = query.count()
    rows = query.order_by(Provider.trading_name, Branch.id).offset(offset).limit(limit).all()
    provenance = _listing_provenance(db, [branch.id for branch, _ in rows])
    return {"items": [{**branch_dict(branch), "provider_name": provider.display_name or provider.trading_name,
                      "service_category": "online_memorial", "prices": _public_price_rows(db, provider, branch), "listing_provenance": provenance.get(branch.id)}
                     for branch, provider in rows], "total": total, "count": len(rows)}


@router.get("/directory/services/{branch_id}")
def public_service(branch_id: int, db: Session = Depends(get_db)):
    row = (db.query(Branch, Provider).join(Provider).filter(Branch.id == branch_id,
           Branch.status == "published", Provider.status == "published", Provider.provider_type.in_(SERVICE_CATEGORIES), _service_source_policy(), _human_service_filter()).one_or_none())
    if not row:
        raise HTTPException(404, "Published service not found")
    branch, provider = row
    provenance = _listing_provenance(db, [branch.id]).get(branch.id)
    verified = (provenance or {}).get("confirmed_services")
    combined = provider.provider_type == "cemetery" and bool(re.search(r"\b(?:cemetery|cemeteries)\b", branch.branch_name, re.I)) and bool(re.search(r"\b(?:crematorium|crematoria)\b", branch.branch_name, re.I)) and not re.search(r"\b(?:institute|association)\b", branch.branch_name, re.I)
    if verified:
        category = next(key for key in VENUE_TYPES if key in verified)
        labels = {"cemetery": "cemetery", "crematorium": "crematorium", "woodland_burial": "natural burial ground"}
        category_label = " and ".join(labels[key] for key in VENUE_TYPES if key in verified).capitalize()
    else:
        category = provider.provider_type
        category_label = "Cemetery and crematorium" if combined else SERVICE_CATEGORIES[category]
    return {**branch_dict(branch), "provider_name": provider.display_name or provider.trading_name,
            "service_category": category, "category_label": category_label,
            "listing_provenance": provenance,
            "location_review": _branch_location_reviews(db, [branch.id]).get(branch.id), "prices": _public_price_rows(db, provider, branch)}


@router.get("/directory/branches/{branch_id}")
def public_branch(branch_id: int, db: Session = Depends(get_db)):
    row = (db.query(Branch, Provider).join(Provider)
           .filter(Branch.id == branch_id, Branch.status == "published",
                   Provider.status == "published", Provider.provider_type == "funeral_director", _obvious_non_director_filter(), _human_service_filter())
           .one_or_none())
    if row is None:
        raise HTTPException(404, "Published funeral director branch not found")
    branch, provider = row
    return {"provider_name": provider.display_name or provider.trading_name,
            "provider_business_name": provider.trading_name, "provider_id": provider.id,
            **branch_dict(branch), "listing_provenance": _listing_provenance(db, [branch.id]).get(branch.id),
            "location_review": _branch_location_reviews(db, [branch.id]).get(branch.id),
            "prices": _public_price_rows(db, provider, branch)}
