import csv
import re
from collections import Counter
from datetime import datetime, timezone
from io import StringIO
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints
from typing import Annotated, Literal
from uuid import UUID
from urllib.parse import urlsplit
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, distinct, text, or_, and_, exists, not_, String, cast
from sqlalchemy.orm import Session, aliased
from app.database import get_db
from app.config import settings
from app.overture_corrections import (council_draft_repair, effective_overture_record, location_fingerprint,
                                      relocation_review_matches, verified_location)
from app.overture_location_review import (cemetery_boundary, duplicate_recommendation, location_duplicate_matches,
                                          verify_overture_place_location)
from app.models import OvertureCandidate, OvertureImportRun, Provider, Branch, AuditEvent, CandidateReviewArchive, SourceObservation
from app.overture_approval import assess_overture_candidate
from app.overture_publication import lookup_postcodes, postcode_location_reason, publication_retry_due, publish_eligible_draft
from app.pricing_enrichment import (
    PRICE_PARSER_VERSION,
    queue_approved_overture_candidates_for_pricing,
    queue_overture_candidate_for_pricing,
    dispatch_queued_price_enrichment,
)
from app.overture_tasks import (
    process_overture_candidates, _is_non_first_party_url, _normalised_assessment_row,
    _overture_website_urls, _overture_coordinate,
    _overture_identity_collision_flags, _existing_provider_match,
    PublicationMatchIndex, publish_overture_drafts, _core_overture_candidate, _overture_candidate_service_class,
)
from app.candidate_quality import OVERTURE_IMPORT_SERVICE_TYPES, normalise_identity_name, is_valid_uk_postcode, normalise_postcode, website_domain
from app.place_identity_discovery import _street_key, discover_council_place
from app.overture_feed import poll_latest_overture_release
from app.identity_review_auth import require_identity_reviewer
from app.service_categories import pilot_category_name_supported, OVERTURE_RELATED_TAXONOMIES
from app.council_venues import COUNCIL_VENUE_SOURCE, VENUE_TYPES
from app.new_listing_handoff import PreparedCouncilVenue, PreparedListing, PriceTransfer, PublicationPostcode, insert_council_draft, insert_prepared_draft, _lock_destination_for_insert, transfer_approved_prices

from app.render_directory_jobs import RenderJobInput, reconcile_render_jobs, render_jobs_available, start_render_job
from app.handoff_run_history import LaptopRun, RUN_HISTORY_ACTION, import_laptop_runs

router = APIRouter(prefix="/api/v1/overture", tags=["Overture discovery and approval"], dependencies=[Depends(require_identity_reviewer)])
OVERTURE_ENRICHMENT_BATCH_SIZE = 20
OVERTURE_ENRICHMENT_FANOUT = 8

class OvertureImportPayload(BaseModel):
    records: list[dict] = Field(min_length=1, max_length=5000)
    source_release: str | None = Field(default=None, max_length=80)


class EnrichmentApprovalPayload(BaseModel):
    review_notes: str = Field(min_length=3, max_length=1000)


class DuplicateResolutionPayload(BaseModel):
    canonical_candidate_id: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=1000)


class CorrectionFields(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)] | None = None
    address_line_1: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)] | None = None
    town_city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    postcode: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12)] | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class CandidateCorrectionPayload(BaseModel):
    fields: CorrectionFields
    source_url: HttpUrl
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    expected_revision: int = Field(ge=0)
    expected_source_observation_id: int | None = Field(ge=1)


class PlaceLocationEvidencePayload(BaseModel):
    council_url: HttpUrl | None = None
    operator_url: HttpUrl | None = None


class RelocationReviewPayload(BaseModel):
    expected_revision: int = Field(ge=1)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class CemeteryDraftRepairPayload(BaseModel):
    map_way_id: int = Field(gt=0)


class CandidateArchivePayload(BaseModel):
    candidate_ids: list[int] = Field(min_length=1, max_length=200)
    queue: str
    action: str
    reason: str = Field(min_length=3, max_length=1000)


class FailedPriceRetryPayload(BaseModel):
    source_run_id: int = Field(gt=0)
    recheck_no_price_sample: bool = False


class NewListingPreviewPayload(BaseModel):
    records: list[dict] = Field(min_length=1, max_length=100)


@router.post("/handoff/preview")
def preview_new_listing_handoff(payload: NewListingPreviewPayload, db: Session = Depends(get_db)):
    """Read-only duplicate screening; does not reserve, transfer or publish listings."""
    from app.new_listing_handoff import preview_destination
    results = []
    seen = set()
    for raw in payload.records:
        gers_id = str(raw.get("gers_id") or "").strip()
        if gers_id and gers_id in seen:
            result = {"status": "review", "reasons": ["duplicate_in_request"], "service_class": None}
        else:
            result = preview_destination(db, raw)
        if gers_id:
            seen.add(gers_id)
        results.append({"gers_id": gers_id, **result})
    return {"items": results, "message": "Preview only; no records were transferred or changed."}


@router.post("/handoff/drafts")
def receive_new_listing_draft(payload: PreparedListing | PreparedCouncilVenue,
                              reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db),
                              publish_council: bool = False, publish_overture: bool = False):
    """Transfer one listing; optionally publish accepted laptop council evidence atomically."""
    if not settings.new_listing_handoff_enabled:
        raise HTTPException(409, "The new-listing handoff is not enabled on this destination.")
    if settings.overture_auto_publish:
        raise HTTPException(409, "Disable automatic publication before accepting draft transfers.")
    if publish_council and not isinstance(payload, PreparedCouncilVenue):
        raise HTTPException(422, "Only verified council venues may publish through the handoff.")
    if publish_overture and (publish_council or not isinstance(payload, PreparedListing)):
        raise HTTPException(422, "Overture publication requires an Overture listing.")
    if publish_overture and db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    try:
        insert = insert_council_draft if isinstance(payload, PreparedCouncilVenue) else insert_prepared_draft
        result = insert(db, payload, reviewer=reviewer)
        if publish_council and result["status"] in {"inserted_draft", "skip_existing_council_venue"}:
            from app.routers.council_venues import publish_laptop_verified_draft

            branch = db.get(Branch, result["branch_id"])
            provider = db.get(Provider, branch.provider_id) if branch else None
            if branch and provider and branch.status == provider.status == "published":
                db.rollback()
                return result
            try:
                db.flush()
                return publish_laptop_verified_draft(result["branch_id"], payload, reviewer, db)
            except HTTPException as exc:
                if exc.status_code not in (409, 422):
                    raise
                db.rollback()
                return {"status": "review", "reasons": [exc.detail]}
        if publish_overture and result["status"] == "inserted_draft" and payload.laptop_publication:
            candidate = db.get(OvertureCandidate, result["candidate_id"])
            postal = payload.publication_postcode
            postcode = " ".join(str(candidate.postcode or "").upper().split())
            postcodes = {postcode: postal.model_dump()} if postal and normalise_postcode(postal.postcode) == normalise_postcode(postcode) else {}
            decision = _publication_decisions(db, [candidate], postcodes, strict=True)[0]
            provider = db.get(Provider, candidate.provider_id)
            branch = db.get(Branch, candidate.branch_id)
            published = publish_eligible_draft(db, candidate, provider, branch, decision["reasons"], enabled=True)
            status = "published" if published else "held"
            candidate.assessment = {**candidate.assessment, "outcome": candidate.outcome,
                "publication_gate": {"status": status, "reasons": decision["reasons"],
                                     "checked_at": datetime.now(timezone.utc).isoformat(), "attempt_count": 1}}
            if published:
                db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                                  action="overture_handoff_published", actor=reviewer,
                                  detail={"laptop_run_id": payload.laptop_publication.run_id, "branch_id": branch.id}))
            db.commit()
            return {**result, "status": "published" if published else "publication_held",
                    "reasons": decision["reasons"], "branch_id": branch.id}
        if result["status"] == "inserted_draft":
            db.commit()
        else:
            db.rollback()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    except Exception:
        db.rollback()
        raise


class ApprovedPriceHandoff(BaseModel):
    candidate_id: int = Field(gt=0)
    gers_id: str = Field(min_length=1, max_length=80)
    source_release: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}\.\d+$")
    prices: list[PriceTransfer] = Field(min_length=1, max_length=500)


@router.post("/handoff/approved-prices")
def receive_approved_price_handoff(payload: ApprovedPriceHandoff, reviewer: str = Depends(require_identity_reviewer),
                                   db: Session = Depends(get_db)):
    if not settings.new_listing_handoff_enabled:
        raise HTTPException(409, "The listing handoff is disabled.")
    candidate = db.query(OvertureCandidate).filter_by(id=payload.candidate_id, gers_id=payload.gers_id,
        source_release=payload.source_release, outcome="auto_approved_published").with_for_update().one_or_none()
    if not candidate or not candidate.provider_id or not candidate.branch_id:
        raise HTTPException(409, "The transfer does not match a published Overture candidate.")
    handed_off = db.query(AuditEvent.id).filter_by(entity_type="overture_candidate", entity_id=candidate.id,
                                                action="new_listing_handoff_imported").first()
    provider = db.query(Provider).filter_by(id=candidate.provider_id, status="published").with_for_update().one_or_none()
    branch = db.query(Branch).filter_by(id=candidate.branch_id, provider_id=candidate.provider_id,
                                      status="published").with_for_update().one_or_none()
    if not handed_off or not provider or not branch:
        raise HTTPException(409, "The transfer does not match a published handoff branch.")
    for price in payload.prices:
        source = urlsplit(price.source_url)
        if (not price.approval or not price.permission or source.scheme != "https" or not source.hostname
                or source.username or source.password or
                (price.amount_upper is not None and price.amount_upper < price.amount)):
            raise HTTPException(422, "Every price must carry a valid review and source permission.")
    counts = transfer_approved_prices(db, candidate, provider, branch, payload.prices, reviewer=reviewer)
    db.commit()
    return {"candidate_id": candidate.id, "branch_id": branch.id, "counts": counts}


@router.post("/handoff/run-history")
def receive_laptop_run_history(
    runs: Annotated[list[LaptopRun], Body(min_length=1, max_length=100)],
    reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db),
):
    try:
        counts = import_laptop_runs(db, runs, reviewer)
        db.commit()
        return counts
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc


def _council_venue_counts(db):
    from app.routers.providers import _human_service_filter, _service_source_policy

    published = and_(Branch.status == "published", Provider.status == "published")
    draft = and_(Branch.status == "draft", Provider.status == "draft")
    observation = aliased(SourceObservation)
    latest = (db.query(func.max(observation.id).label("id"))
              .join(Branch, Branch.id == observation.branch_id).join(Provider, Provider.id == Branch.provider_id)
              .filter(observation.source_type == COUNCIL_VENUE_SOURCE,
                      or_(and_(published, observation.review_status == "accepted",
                               _human_service_filter(), _service_source_policy()),
                          and_(draft, observation.review_status == "pending")))
              .group_by(Branch.id).subquery())
    counts = {category: {"category": category, "published": 0, "draft": 0} for category in VENUE_TYPES}
    totals = {"published": 0, "draft": 0}
    for status, data in (db.query(Branch.status, SourceObservation.observed_data)
                         .join(SourceObservation, SourceObservation.branch_id == Branch.id)
                         .join(latest, latest.c.id == SourceObservation.id)):
        services = (data or {}).get("services") or {}
        categories = [category for category in VENUE_TYPES if services.get(category) is True]
        if categories:
            totals[status] += 1
            for category in categories:
                counts[category][status] += 1
    return {"items": list(counts.values()), "totals": totals}


@router.get("/service-category-summary")
def service_category_summary(db: Session = Depends(get_db)):
    """Counts from stored assessments, not a live reclassification or publication count."""
    groups = {}
    for assessment, outcome in db.query(OvertureCandidate.assessment, OvertureCandidate.outcome):
        category = str((assessment if isinstance(assessment, dict) else {}).get("service_class") or "unclassified")
        group = groups.setdefault(category, {"category": category, "total": 0, "outcomes": {}})
        group["total"] += 1
        status = outcome or "unknown"
        group["outcomes"][status] = group["outcomes"].get(status, 0) + 1
    from collections import Counter
    from app.routers.providers import public_cemetery_inventory

    public_cemeteries = public_cemetery_inventory(db)
    council_run = (db.query(OvertureImportRun).filter(
        OvertureImportRun.status == "completed",
        OvertureImportRun.outcomes["_meta"]["run_type"].as_string() == "council_venue_publication",
    ).order_by(OvertureImportRun.id.desc()).first())
    coverage = None
    if council_run:
        data = council_run.outcomes or {}
        authorities = list((data.get("authorities") or {}).values())
        verified = {"published", "already_published"}
        coverage = {
            "run_id": council_run.id, "completed_at": council_run.completed_at,
            "checked": len(authorities), "reachable": sum(bool(row.get("reachable")) for row in authorities),
            "with_verified_venues": sum(bool(verified.intersection(row.get("venue_statuses", []))) for row in authorities),
            "with_inventory": (sum(bool(row.get("inventory_venues")) for row in authorities)
                               if any("inventory_venues" in row for row in authorities) else None),
        }
    return {"items": sorted(groups.values(), key=lambda group: group["category"]),
            "public_cemeteries": {"total": len(public_cemeteries), "by_source": Counter(row["source"] for row in public_cemeteries),
                                  "listings": public_cemeteries},
            "council_coverage": coverage,
            "council_venues": _council_venue_counts(db),
            "related_feed_enabled": settings.overture_related_services_enabled,
            "note": "Counts reflect stored candidate assessments and may differ from live provider or branch publication status."}


@router.get("/publication/preview")
def preview_publication(after_id: int = 0, limit: int = 100, candidate_ids: str | None = None, discover_evidence: bool = False, db: Session = Depends(get_db)):
    """Preview linked drafts without changing candidates or provider records."""
    if not 1 <= limit <= 100 or after_id < 0:
        raise HTTPException(400, "limit must be 1–100 and after_id must be non-negative")
    query = db.query(OvertureCandidate).filter(
        OvertureCandidate.id > after_id,
        OvertureCandidate.outcome.in_(["enrichment_approved", "exception_review"]),
    )
    if candidate_ids is not None:
        ids = candidate_ids.split(",")
        if len(ids) > limit or not all(re.fullmatch(r"[1-9][0-9]{0,8}", item) for item in ids):
            raise HTTPException(400, "Supply up to limit positive candidate IDs.")
        query = query.filter(OvertureCandidate.id.in_(list(map(int, ids))))
    if discover_evidence and (candidate_ids is None or len(ids) > 5):
        raise HTTPException(400, "Fresh evidence requires an explicit list of up to five candidates.")
    candidates = query.order_by(OvertureCandidate.id).limit(limit).all()
    postcodes = lookup_postcodes([c.postcode for c in candidates], include_diagnostics=True)
    items = _publication_decisions(db, candidates, postcodes, discover_evidence=discover_evidence)
    return {"items": items, "checked": len(items),
            "eligible": sum(1 for item in items if item["eligible"]),
            "next_after_id": candidates[-1].id if len(candidates) == limit else None}


def _publication_decision(db, candidate, postcodes, *, discover_evidence=False, lock_reattachment=False):
    """Use the same eligibility rules for previews and publication writes."""
    return _publication_decisions(db, [candidate], postcodes, discover_evidence=discover_evidence,
                                  lock_reattachment=lock_reattachment)[0]


def _website_only_exception(candidate):
    """A missing website alone does not invalidate an Overture place."""
    return (candidate.outcome == "exception_review" and
            set(filter(None, str((candidate.assessment or {}).get("reasons") or "").split(";")))
            == {"overture_first_party_website_unavailable"})


def _publication_decisions(db, candidates, postcodes, *, match_index=None, strict=False,
                           discover_evidence=False, lock_reattachment=False):
    from app.overture_linked_drafts import discover_linked_branch, reattachment_plan
    from app.overture_service_evidence import SPECIALIST_CLASSES, VENUE_CLASSES, branch_proof_matches, transferred_branch_evidence

    transferred_ids = {entity_id for (entity_id,) in db.query(AuditEvent.entity_id).filter(
        AuditEvent.entity_type == "overture_candidate",
        AuditEvent.action == "new_listing_handoff_imported",
        AuditEvent.entity_id.in_([candidate.id for candidate in candidates]),
    )}
    items = []
    for candidate in candidates:
        raw = effective_overture_record(candidate)
        import_run = db.get(OvertureImportRun, candidate.last_import_run_id) if candidate.last_import_run_id else None
        related_pilot = bool(import_run and ((import_run.outcomes or {}).get("_meta") or {}).get("ingestion_method") == "thurrock_related_pilot")
        row = _normalised_assessment_row(raw)
        evidence = dict(candidate.first_party_evidence or {})
        scope = str(raw.get("geography_scope") or "thurrock").lower()
        point = evidence.get("point_in_scope")
        observation = db.get(SourceObservation, candidate.source_observation_id) if candidate.source_observation_id else None
        gate = (candidate.assessment or {}).get("publication_gate") or {}
        transferred = bool(candidate.id in transferred_ids or gate.get("reason") == "awaiting_publication_check"
                           or gate.get("source") == "handoff"
                           or (observation and (observation.observed_data or {}).get("handoff") is True))
        known_class = (candidate.assessment or {}).get("service_class")
        provider = db.get(Provider, candidate.provider_id) if candidate.provider_id else None
        branch = db.get(Branch, candidate.branch_id) if candidate.branch_id else None
        private_draft = bool(provider and branch and provider.status == branch.status == "draft"
                             and branch.provider_id == provider.id)
        fresh = {}
        proposal = None
        discovery_reasons = []
        if (discover_evidence and transferred and private_draft and not (candidate.assessment or {}).get("duplicate_review")
                and not transferred_branch_evidence(evidence, row, known_class)):
            fresh = discover_linked_branch(raw, row, known_class)
            proposal = fresh.pop("location", None)
            evidence.update(fresh)
            if proposal:
                values = proposal["values"]
                fields = (candidate.approved_corrections or {}).get("fields") or {}
                matches = location_duplicate_matches(db, candidate, values=values)
                from app.overture_tasks import _overture_coordinate_distance_metres
                distance = _overture_coordinate_distance_metres(_overture_coordinate(raw), _overture_coordinate(values))
                if any(matches.values()):
                    discovery_reasons.append("verified_location_duplicate_requires_review")
                if distance is None or distance > 5000:
                    discovery_reasons.append("material_verified_location_change_requires_review")
                if any(key in fields and fields[key]["value"] != value for key, value in values.items()):
                    discovery_reasons.append("verified_location_conflicts_with_reviewed_correction")
                if not discovery_reasons:
                    raw = {**raw, **values}
                    row = {**row, **values}
                    new_postcodes = lookup_postcodes([values["postcode"]], include_diagnostics=True)
                    postcodes = {**postcodes, **new_postcodes}
                    proposal["source_observation_id"] = candidate.source_observation_id
                else:
                    proposal = None
        confirmed_branch = transferred and transferred_branch_evidence(evidence, row, known_class)
        parent_for_move, move_reason = reattachment_plan(
            db, candidate, provider, branch, evidence.get("service_branch_evidence")
            if confirmed_branch and known_class == "funeral_director_candidate" else None,
            lock=lock_reattachment,
        )
        duplicate, coordinate_conflict = _overture_identity_collision_flags(db, candidate)
        verified_website = evidence.get("verification_status") == "reachable" and evidence.get("robots_allowed") is True
        existing_conflict, parent = _existing_provider_match(db, row, candidate=candidate, verified_website=verified_website,
            verified_location=evidence.get("identity_evidence_status") == "matched", match_index=match_index, strict=strict,
            verified_distinct_branch=confirmed_branch and known_class == "funeral_director_candidate")
        assessment = assess_overture_candidate(
            row, first_party_evidence=evidence,
            point_in_england=point if scope == "england" else None,
            point_in_thurrock=point if scope != "england" else None,
            geography_scope=scope, duplicate_conflict=duplicate,
            include_related=settings.overture_related_services_enabled or related_pilot,
            location_conflict=coordinate_conflict, existing_provider_conflict=existing_conflict,
        )
        reasons = [r for r in assessment.get("reasons", "").split(";") if r]
        reasons.extend(discovery_reasons)
        if move_reason:
            reasons.append(move_reason)
        location = verified_location(candidate)
        if location:
            matches = location_duplicate_matches(db, candidate, values=location["values"])
            if any(matches.values()):
                reasons.append("verified_location_duplicate_requires_review")
            if location.get("requires_publication_review") and not relocation_review_matches(candidate, location):
                reasons.append("material_verified_location_change_requires_review")
        if (candidate.assessment or {}).get("duplicate_review"):
            reasons.append("reviewed_duplicate_or_location_conflict")
        if not _core_overture_candidate(candidate):
            reasons.append("registration_only_service")
        service_class = assessment.get("service_class")
        confirmed_branch = confirmed_branch and known_class == service_class
        proof = evidence.get("service_branch_evidence")
        proved_branch = branch_proof_matches(proof, row, service_class)
        matches = {}
        if transferred and service_class in VENUE_CLASSES | SPECIALIST_CLASSES:
            municipal = evidence.get("independent_place_identity") or {}
            matched_council = (service_class in VENUE_CLASSES and municipal.get("status") == "matched"
                               and municipal.get("source") == "council_operated"
                               and municipal.get("site_status") == "operating")
            if not confirmed_branch and not matched_council and not proposal:
                reasons.append("transferred_specialist_service_not_confirmed" if service_class in SPECIALIST_CLASSES
                               else "transferred_venue_address_not_confirmed")
            if service_class in VENUE_CLASSES:
                matches = location_duplicate_matches(db, candidate, values=row)
                if any(matches.values()):
                    reasons.append("verified_location_duplicate_requires_review")
        else:
            matches = {}

        if ((strict or settings.new_listing_workflow_enabled)
                and service_class in VENUE_CLASSES and not proved_branch and not proposal
                and evidence.get("identity_evidence_status") != "matched"
                and (evidence.get("independent_place_identity") or {}).get("status") != "matched"):
            # A valid nearby postcode does not prove that a burial ground's
            # name and address refer to the same place. Require named,
            # first-party corroboration until stronger operator checks exist.
            reasons.append("place_identity_not_independently_confirmed")
        if ((strict or settings.new_listing_workflow_enabled) and service_class in SPECIALIST_CLASSES
                and candidate.outcome != "auto_approved_published" and not proved_branch):
            reasons.append("specialist_service_and_branch_not_confirmed")
        # Apply the same first-party category and identity checks to related
        # services imported across England as to the original bounded pilot.
        if related_pilot or assessment.get("service_class") in set(OVERTURE_RELATED_TAXONOMIES.values()):
            name_key = normalise_identity_name(candidate.candidate_name)
            postcode_key = "".join(str(candidate.postcode or "").upper().split())
            structured = evidence.get("related_business_evidence") or []
            structured_match = any(isinstance(item, dict)
                and item.get("source") == "schema_org"
                and assessment.get("service_class") in (item.get("categories") or [])
                and name_key and normalise_identity_name(item.get("name")) == name_key
                and postcode_key and "".join(str(item.get("postcode") or "").upper().split()) == postcode_key
                for item in structured if isinstance(structured, list))
            if not structured_match and not pilot_category_name_supported(assessment.get("service_class"), candidate.candidate_name):
                reasons.append("pilot_service_type_needs_review")
            if candidate.outcome != "enrichment_approved":
                reasons.append("pilot_requires_enrichment_approval")
            title = str(evidence.get("page_title") or "")
            title_key = normalise_identity_name(title)
            if not structured_match and (not name_key or name_key not in title_key):
                reasons.append("pilot_website_identity_needs_review")
            if assessment.get("service_class") == "stationery" and re.search(r"\b(?:equipment|machinery|supplies)\s+(?:supplier|supply|sales)\b", title, re.I):
                reasons.append("pilot_website_service_conflict")
            mentioned_outward = re.search(r"\b([A-Z]{1,2}\d{1,2}[A-Z]?)\b", title.upper())
            if mentioned_outward and not str(candidate.postcode or "").upper().replace(" ", "").startswith(mentioned_outward.group(1)):
                reasons.append("pilot_website_area_conflict")
            # Cross-category/place duplicates must be resolved before public
            # display, including two Overture IDs imported in the same batch.
            # Sources may omit spaces or vary case in the same UK postcode.
            # Compare the normalised value so format variations do not bypass
            # the duplicate hold; never merge or delete either candidate.
            postcode_normalised = "".join(str(candidate.postcode or "").upper().split())
            peers = db.query(OvertureCandidate).filter(OvertureCandidate.id != candidate.id,
                func.upper(func.replace(OvertureCandidate.postcode, " ", "")) == postcode_normalised).all() if postcode_normalised else []
            identity = normalise_identity_name(candidate.candidate_name)
            if identity and any(normalise_identity_name(peer.candidate_name) == identity for peer in peers):
                reasons.append("pilot_possible_duplicate_needs_review")
        website_only_exception = _website_only_exception(candidate)
        if (candidate.status != candidate.outcome or
                not (candidate.outcome == "enrichment_approved" or website_only_exception)):
            reasons.append("candidate_no_longer_eligible_for_publication")
        if candidate.approved_corrections and candidate.last_checked_at is None:
            reasons.append("candidate_correction_requires_reassessment")
        postcode_key = " ".join(str(row.get("postcode") if proposal else candidate.postcode or "").upper().split())
        location_reason = postcode_location_reason(raw, postcodes.get(postcode_key))
        if location_reason:
            reasons.append(location_reason)
        if not proposal and "".join(str(raw.get("postcode") or "").upper().split()) != "".join(str(candidate.postcode or "").upper().split()):
            reasons.append("candidate_source_postcode_mismatch")
        provider = db.get(Provider, candidate.provider_id) if candidate.provider_id else None
        branch = db.get(Branch, candidate.branch_id) if candidate.branch_id else None
        if not provider and not branch and not candidate.provider_id and not candidate.branch_id:
            if parent and parent.status not in {"draft", "published"}:
                reasons.append("provider_or_branch_not_publishable")
        elif not provider or not branch or branch.provider_id != provider.id:
            reasons.append("linked_draft_missing_or_inconsistent")
        elif provider.status not in {"draft", "published"} or branch.status not in {"draft", "published"}:
            reasons.append("provider_or_branch_not_publishable")
        if transferred and branch and not proposal and (location or council_draft_repair(candidate)
                                       or (candidate.approved_corrections or {}).get("fields")):
            if (normalise_postcode(branch.postcode) != normalise_postcode(row.get("postcode"))
                    or _street_key(branch.address_line_1) != _street_key(row.get("address_line_1"))
                    or _overture_coordinate(raw) != _overture_coordinate(
                        {"latitude": branch.latitude, "longitude": branch.longitude})):
                reasons.append("verified_address_or_point_differs_from_draft")
        if proved_branch or confirmed_branch:
            if postcode_location_reason(raw, postcodes.get(postcode_key), max_distance_km=0.5):
                reasons.append("first_party_branch_point_not_confirmed")
            if branch:
                branch_row = {**row, "postcode": branch.postcode, "address_line_1": branch.address_line_1}
                if (not (branch_proof_matches(proof, branch_row, service_class)
                         or (transferred and transferred_branch_evidence(evidence, branch_row, service_class)))
                        or postcode_location_reason({"postcode": branch.postcode, "latitude": branch.latitude,
                                                     "longitude": branch.longitude},
                                                    postcodes.get(postcode_key), max_distance_km=0.5)):
                    reasons.append("linked_draft_location_not_confirmed")
            host = website_domain((proof or {}).get("source_url") or evidence.get("website_url"))
            if not host or any(domain and domain != host for domain in map(website_domain, (
                row.get("website"), getattr(provider, "website", None), getattr(branch, "website", None)
            ))):
                reasons.append("first_party_branch_website_conflict")
        if provider and provider.provider_type != OVERTURE_IMPORT_SERVICE_TYPES.get(assessment.get("service_class")):
            reasons.append("provider_service_class_mismatch")
        municipal = evidence.get("independent_place_identity") or {}
        if municipal.get("source") == "council_operated" and candidate.outcome != "auto_approved_published":
            authority_host = website_domain(municipal.get("activity_url"))
            websites = [row.get("website"), evidence.get("website_url"), getattr(branch, "website", None),
                        getattr(provider, "website", None)]
            if any(host and not (host == authority_host or host.endswith("." + authority_host))
                   for host in map(website_domain, websites)):
                reasons.append("cemetery_website_outside_verified_council")
            verified_postcode = municipal.get("matched_postcode")
            repair = council_draft_repair(candidate)
            postcode_matches = bool(verified_postcode and verified_postcode == normalise_postcode(candidate.postcode))
            mapped_point_matches = repair and _overture_coordinate(raw) == tuple(repair.get("point", ()))
            if repair and not verified_postcode:
                reasons.append("council_cemetery_postcode_not_confirmed")
            if (not authority_host or municipal.get("site_status") != "operating"
                    or _street_key(row.get("address_line_1")) != municipal.get("matched_street")
                    or (not postcode_matches and not (mapped_point_matches and not verified_postcode))
                    or postcode_location_reason(raw, postcodes.get(postcode_key), max_distance_km=0.5)):
                reasons.append("council_cemetery_point_not_confirmed")
            if branch and (_street_key(branch.address_line_1) != municipal.get("matched_street")
                           or normalise_postcode(branch.postcode) != normalise_postcode(candidate.postcode)
                           or postcode_location_reason({"postcode": branch.postcode, "latitude": branch.latitude,
                                                        "longitude": branch.longitude}, postcodes.get(postcode_key), max_distance_km=0.5)):
                reasons.append("council_cemetery_draft_location_not_confirmed")
            if any(location_duplicate_matches(db, candidate, values=row).values()):
                reasons.append("verified_location_duplicate_requires_review")
        items.append({"candidate_id": candidate.id, "name": candidate.candidate_name,
                      "postcode": candidate.postcode, "eligible": not reasons,
                      "reasons": list(dict.fromkeys(reasons)), "handoff": transferred,
                      "duplicate_matches": matches,
                      "discovered_evidence": fresh, "location_proposal": proposal,
                      "reattach_provider_id": parent_for_move.id if parent_for_move else None})
    return items


@router.get("/candidates/{candidate_id}/duplicate-recommendation")
def preview_duplicate_recommendation(candidate_id: int, council_url: HttpUrl, postcode: str, map_way_id: int,
                                     db: Session = Depends(get_db)):
    candidate = db.get(OvertureCandidate, candidate_id)
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    try:
        return duplicate_recommendation(db, candidate, str(council_url), postcode, map_way_id)
    except (OSError, ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)[:240]) from exc


@router.post("/candidates/{candidate_id}/approve-relocation")
def approve_verified_relocation(candidate_id: int, payload: RelocationReviewPayload,
                                reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    candidate = db.query(OvertureCandidate).filter_by(id=candidate_id).with_for_update().one_or_none()
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    corrections = candidate.approved_corrections or {}
    location = verified_location(candidate)
    if (candidate.outcome not in {"exception_review", "enrichment_approved"} or candidate.status != candidate.outcome
            or candidate.provider_id or candidate.branch_id or not location.get("requires_publication_review")
            or corrections.get("revision") != payload.expected_revision or (candidate.assessment or {}).get("duplicate_review")
            or any(location_duplicate_matches(db, candidate, values=location.get("values")).values())):
        raise HTTPException(409, "The verified relocation is stale, linked, or needs duplicate review.")
    if relocation_review_matches(candidate, location):
        return {"status": "already_approved", "candidate_id": candidate_id}
    review = {"location_fingerprint": location_fingerprint(location), "reviewer": reviewer,
              "reason": payload.reason, "reviewed_at": datetime.now(timezone.utc).isoformat()}
    candidate.approved_corrections = {**corrections, "relocation_review": review}
    assessment = dict(candidate.assessment or {})
    gate = dict(assessment.get("publication_gate") or {})
    assessment["previous_place_identity_gate"] = gate or {"status": "held"}
    assessment["publication_gate"] = {"status": "held", "reason": "awaiting_publication_check"}
    candidate.assessment = assessment
    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate_id, actor=reviewer,
                      action="verified_relocation_approved", detail={**review, "verified_location": location}))
    db.commit()
    return {"status": "approved_for_publication_check", "candidate_id": candidate_id}


@router.post("/candidates/{candidate_id}/repair-council-draft")
def repair_council_cemetery_draft(candidate_id: int, payload: CemeteryDraftRepairPayload,
                                  reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    from app.overture_tasks import _point_in_ring

    candidate = db.get(OvertureCandidate, candidate_id)
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    if (candidate.outcome != "enrichment_approved" or not candidate.branch_id
            or _overture_candidate_service_class(candidate) != "cemetery"):
        raise HTTPException(409, "A linked, unpublished cemetery draft is required.")
    raw = effective_overture_record(candidate)
    row = _normalised_assessment_row(raw)
    observation_id = candidate.source_observation_id
    point = _overture_coordinate(raw)
    evidence = discover_council_place(candidate.candidate_name, candidate.postcode, address=row.get("address_line_1"))
    if evidence.get("status") != "matched" or evidence.get("source") != "council_operated":
        raise HTTPException(422, "The council did not verify the operating cemetery and street.")
    try:
        ring, mapped = cemetery_boundary(evidence["matched_name"], payload.map_way_id)
    except (OSError, ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)[:240]) from exc
    if not point or not _point_in_ring(*point, ring):
        raise HTTPException(422, "The original point is outside the independently mapped cemetery.")
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    db.refresh(candidate, with_for_update=True)
    provider = db.query(Provider).filter_by(id=candidate.provider_id).with_for_update().one_or_none()
    branch = db.query(Branch).filter_by(id=candidate.branch_id).with_for_update().one_or_none()
    if (candidate.status != "enrichment_approved" or candidate.outcome != candidate.status or not provider or not branch
            or provider.status != "draft" or branch.status != "draft" or branch.provider_id != provider.id
            or candidate.source_observation_id != observation_id or effective_overture_record(candidate) != raw
            or db.query(Branch).filter_by(provider_id=provider.id).count() != 1
            or db.query(OvertureCandidate).filter(OvertureCandidate.id != candidate_id, OvertureCandidate.provider_id == provider.id).count()
            or any(location_duplicate_matches(db, candidate, values=row).values())):
        raise HTTPException(409, "The draft is shared, changed, published, or has possible duplicates.")
    if _overture_coordinate({"latitude": branch.latitude, "longitude": branch.longitude}) != point:
        raise HTTPException(409, "The draft pin differs from the corroborated source point.")
    website = evidence["activity_url"]
    previous = {"provider_website": provider.website, "branch_website": branch.website,
                "branch_address": branch.address_line_1, "branch_town": branch.town_city}
    repair = {**mapped, "source_observation_id": observation_id, "point": list(point), "website": website}
    branch.website = provider.website = website
    address, _, town = evidence["matched_address"].partition(",")
    branch.address_line_1 = address.strip()
    if town.strip() and "," not in town and not is_valid_uk_postcode(town.strip()):
        branch.town_city = town.strip()
    candidate.first_party_evidence = {**(candidate.first_party_evidence or {}), "independent_place_identity": evidence,
                                     "council_draft_repair": repair, "website_url": website}
    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate_id, actor=reviewer,
                      action="council_cemetery_draft_repaired", detail={**repair, "previous": previous, "council_evidence": evidence}))
    db.commit()
    return {"status": "draft_repaired", "candidate_id": candidate_id, "verified_postcode": evidence.get("matched_postcode"), **repair}


class PublicationTarget(BaseModel):
    id: int = Field(gt=0)
    gers_id: str = Field(min_length=1, max_length=80)


class HandoffPublicationRun(BaseModel):
    operation_id: UUID
    targets: list[PublicationTarget] = Field(min_length=1, max_length=5000)


class HandoffPublicationBatch(BaseModel):
    offset: int = Field(ge=0)
    postcodes: dict[str, PublicationPostcode] = Field(max_length=50)


@router.post("/publication/handoff-runs")
def start_handoff_publication(payload: HandoffPublicationRun, reviewer: str = Depends(require_identity_reviewer),
                              db: Session = Depends(get_db)):
    """Open an explicit run for transferred drafts without enabling automated jobs."""
    if not settings.new_listing_handoff_enabled:
        raise HTTPException(409, "The listing handoff is disabled.")
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    targets = {item.id: item.gers_id for item in payload.targets}
    if len(targets) != len(payload.targets) or len(set(targets.values())) != len(targets):
        raise HTTPException(422, "The publication allowlist contains repeated identities.")
    ids = sorted(targets)
    fingerprint = location_fingerprint([(i, targets[i]) for i in ids])
    operation_id = str(payload.operation_id)
    prior = db.query(OvertureImportRun).filter(
        OvertureImportRun.outcomes["_meta"]["handoff_operation_id"].as_string() == operation_id,
    ).one_or_none()
    if prior:
        if prior.outcomes["_meta"]["allowlist_fingerprint"] != fingerprint:
            raise HTTPException(409, "The operation already has a different allowlist.")
        return _run_dict(prior)
    handed_off = exists().where(AuditEvent.entity_type == "overture_candidate",
                                AuditEvent.entity_id == OvertureCandidate.id,
                                AuditEvent.action == "new_listing_handoff_imported")
    current = dict(db.query(OvertureCandidate.id, OvertureCandidate.gers_id).filter(
        OvertureCandidate.id.in_(ids), handed_off,
    ).all())
    if current != targets:
        raise HTTPException(409, "The allowlist must match transferred Overture identities.")
    run = OvertureImportRun(status="queued", records_received=len(ids), records_processed=0,
        outcomes={"_meta": {"run_type": "handoff_publication", "ingestion_method": "automatic_publication",
                            "handoff_operation_id": operation_id, "allowlist_fingerprint": fingerprint,
                            "requested_by": reviewer, "candidate_ids": ids}, "published": 0, "held": 0})
    db.add(run)
    db.commit()
    return _run_dict(run)


@router.post("/publication/handoff-runs/{run_id}/batch")
def apply_handoff_publication(run_id: int, payload: HandoffPublicationBatch, db: Session = Depends(get_db)):
    """Check one locked batch with laptop postcode evidence and current staging duplicates."""
    if not settings.new_listing_handoff_enabled:
        raise HTTPException(409, "The listing handoff is disabled.")
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    _lock_destination_for_insert(db)
    run = db.query(OvertureImportRun).filter_by(id=run_id).with_for_update().one_or_none()
    outcomes = dict(run.outcomes or {}) if run else {}
    meta = outcomes.get("_meta") or {}
    if not run or meta.get("run_type") != "handoff_publication":
        raise HTTPException(404, "The handoff publication run was not found.")
    if run.status == "completed" or payload.offset < run.records_processed:
        return {**_run_dict(run), "items": []}
    if payload.offset != run.records_processed or run.status not in {"queued", "processing"}:
        raise HTTPException(409, "The batch must start at the current run offset.")
    ids = meta["candidate_ids"][payload.offset:payload.offset + 25]
    candidates = db.query(OvertureCandidate).filter(OvertureCandidate.id.in_(ids)).order_by(OvertureCandidate.id).all()
    postal_keys = {" ".join(str(candidate.postcode or "").upper().split()) for candidate in candidates}
    postcode_results = {key: value.model_dump() for key, value in payload.postcodes.items() if key in postal_keys}
    decisions = _publication_decisions(db, candidates, postcode_results, match_index=PublicationMatchIndex(db), strict=True)
    now = datetime.now(timezone.utc)
    run.started_at = run.started_at or now
    results = []
    for candidate, decision in zip(candidates, decisions, strict=True):
        reasons = decision["reasons"]
        provider = db.get(Provider, candidate.provider_id) if candidate.provider_id else None
        branch = db.get(Branch, candidate.branch_id) if candidate.branch_id else None
        private = bool(provider and branch and provider.status == branch.status == "draft")
        if not private:
            reasons.append("transferred_draft_not_private")
        published = publish_eligible_draft(db, candidate, provider, branch, reasons, enabled=True)
        status = "published" if published else "held"
        assessment = dict(candidate.assessment or {})
        if private:
            assessment["outcome"] = candidate.outcome
            assessment["publication_gate"] = {"status": status, "reasons": reasons, "run_id": run.id,
                                              "checked_at": now.isoformat(), "attempt_count": 1, "source": "handoff"}
            candidate.assessment = assessment
        outcomes[status] += 1
        results.append({"candidate_id": candidate.id, "branch_id": candidate.branch_id, "status": status,
                        "name": candidate.candidate_name, "postcode": candidate.postcode,
                        "category": assessment.get("service_class"), "reasons": reasons})
    for missing_id in set(ids) - {candidate.id for candidate in candidates}:
        outcomes["held"] += 1
        results.append({"candidate_id": missing_id, "status": "held", "reasons": ["transferred_draft_missing"]})
    run.records_processed += len(ids)
    run.outcomes = outcomes
    run.status = "completed" if run.records_processed == run.records_received else "processing"
    if run.status == "completed":
        run.completed_at = datetime.now(timezone.utc)
    db.commit()
    return {**_run_dict(run), "items": results}


@router.post("/publication/runs", status_code=202)
def start_publication_run(retry_held: bool = True, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    if not settings.overture_auto_publish:
        raise HTTPException(409, "Overture automatic publication is disabled.")
    db.execute(text("SELECT pg_advisory_xact_lock(196512032)"))
    active = db.query(OvertureImportRun).filter(OvertureImportRun.status.in_(["queued", "processing"])).order_by(OvertureImportRun.id.desc()).all()
    for run in active:
        if ((run.outcomes or {}).get("_meta") or {}).get("run_type") == "publication":
            return {"run_id": run.id, "status": run.status, "candidates_queued": run.records_received}
    candidates = db.query(OvertureCandidate).filter(
        OvertureCandidate.outcome.in_(["enrichment_approved", "exception_review"]),
        OvertureCandidate.status == OvertureCandidate.outcome).order_by(OvertureCandidate.id).all()
    ids = []
    for candidate in candidates:
        if not _core_overture_candidate(candidate) or not (candidate.outcome == "enrichment_approved" or (settings.new_listing_workflow_enabled and _website_only_exception(candidate))):
            continue
        if settings.new_listing_workflow_enabled:
            source_run = db.get(OvertureImportRun, candidate.last_import_run_id) if candidate.last_import_run_id else None
            source_meta = ((source_run.outcomes or {}).get("_meta") or {}) if source_run else {}
            gate = (candidate.assessment or {}).get("publication_gate") or {}
            if (not source_run or source_run.status != "completed"
                    or source_meta.get("run_type") not in {"new_listing_scan", "new_listing_pilot"}
                    or (gate.get("checked_at") and not (retry_held and gate.get("status") == "held"))):
                continue
        if retry_held or publication_retry_due(candidate):
            ids.append(candidate.id)
    if not ids:
        return {"run_id": None, "status": "empty", "candidates_queued": 0}
    run = OvertureImportRun(status="queued", records_received=len(ids), records_processed=0,
        outcomes={"_meta": {"run_type": "publication", "ingestion_method": "automatic_publication",
                  "candidate_ids": ids, "target_count": len(ids), "requested_by": reviewer}})
    db.add(run)
    db.commit()
    try:
        task = publish_overture_drafts.delay(run.id)
        run.celery_task_id = task.id
        db.commit()
    except Exception:
        run.status = "failed"
        run.error_message = "Publication task could not be dispatched"
        run.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise
    return {"run_id": run.id, "status": run.status, "candidates_queued": len(ids)}


def _run_dict(run, db=None):
    metadata = ((run.outcomes or {}).get("_meta", {}) or {})
    public_metadata = {key: value for key, value in metadata.items() if key != "candidate_ids"}
    target_count = int(metadata.get("target_count") or run.records_received or 0)
    candidates_processed = int(run.records_processed or 0)
    candidate_ids = metadata.get("candidate_ids") or []
    live_candidate_outcomes = None
    if (db is not None and metadata.get("run_type") in {"new_listing_scan", "new_listing_pilot"}
            and run.status in {"processing", "price_enrichment"}):
        checked = db.query(OvertureCandidate).filter(
            OvertureCandidate.last_import_run_id == run.id,
            OvertureCandidate.last_checked_at.is_not(None))
        candidates_processed = checked.count()
        live_candidate_outcomes = dict(db.query(
            OvertureCandidate.outcome, func.count(OvertureCandidate.id),
        ).filter(OvertureCandidate.last_import_run_id == run.id,
                 OvertureCandidate.last_checked_at.is_not(None)).group_by(OvertureCandidate.outcome).all())
    if (db is not None and metadata.get("run_type") == "enrichment_retry"
            and candidate_ids and run.status in {"queued", "running", "processing", "price_enrichment"}):
        # Candidate rows commit independently within each worker batch. Count
        # their completion timestamps for live portal progress instead of
        # making users wait for the whole batch to finish.
        candidates_processed = db.query(func.count(OvertureCandidate.id)).filter(
            OvertureCandidate.id.in_([int(value) for value in candidate_ids]),
            OvertureCandidate.last_checked_at.is_not(None),
        ).scalar() or 0
        live_candidate_outcomes = dict(db.query(
            OvertureCandidate.outcome, func.count(OvertureCandidate.id),
        ).filter(
            OvertureCandidate.id.in_([int(value) for value in candidate_ids]),
            OvertureCandidate.last_checked_at.is_not(None),
        ).group_by(OvertureCandidate.outcome).all())
    prices_queued = int(metadata.get("pricing_enrichment_queued") or 0)
    prices_terminal = int(metadata.get("pricing_enrichment_terminal") or 0)
    price_outcomes = metadata.get("pricing_enrichment_outcomes") or {}
    retryable_price_failures = 0
    if db is not None and metadata.get("run_type") in {"enrichment_retry", "price_retry"} and candidate_ids:
        failure_rows = db.query(OvertureCandidate.first_party_evidence).filter(
            OvertureCandidate.id.in_([int(value) for value in candidate_ids]),
        ).all()
        retryable_price_failures = sum(
            1 for (evidence,) in failure_rows
            if ((evidence or {}).get("pricing_enrichment") or {}).get("status") == "failed"
            and int(((evidence or {}).get("pricing_enrichment") or {}).get("overture_run_id") or 0) == int(run.id)
        )
    if (db is not None and metadata.get("run_type") in {"enrichment_retry", "price_retry"}
            and candidate_ids and run.status in {"queued", "running", "processing", "price_enrichment"}):
        # Per-candidate markers are committed independently by the price
        # workers. Read them directly so concurrent status updates cannot make
        # the portal counters lag or lose a terminal result.
        price_rows = db.query(OvertureCandidate.id, OvertureCandidate.first_party_evidence).filter(
            OvertureCandidate.id.in_([int(value) for value in candidate_ids]),
        ).all()
        price_outcomes = {}
        prices_queued = 0
        prices_terminal = 0
        for _, evidence in price_rows:
            marker = (evidence or {}).get("pricing_enrichment") or {}
            if int(marker.get("overture_run_id") or 0) != int(run.id):
                continue
            prices_queued += 1
            terminal_status = marker.get("run_terminal_status")
            if terminal_status:
                prices_terminal += 1
                price_outcomes[terminal_status] = price_outcomes.get(terminal_status, 0) + 1
    return {"id": run.id, "status": run.status, "source_release": run.source_release,
        "records_received": run.records_received, "records_imported": run.records_imported,
        "records_updated": run.records_updated, "records_processed": run.records_processed,
        "progress": {"candidates_total": target_count,
            "candidates_processed": candidates_processed,
            "candidates_percent": round(100 * min(candidates_processed, target_count) / target_count) if target_count else 100,
            "prices_queued": prices_queued, "prices_terminal": prices_terminal,
            "prices_pending": max(0, prices_queued - prices_terminal),
            "retryable_price_failures": retryable_price_failures,
            "price_outcomes": price_outcomes},
        "outcomes": {**(live_candidate_outcomes if live_candidate_outcomes is not None else
            {key: value for key, value in (run.outcomes or {}).items() if key != "_meta"}),
            "_meta": public_metadata},
        "ingestion_method": metadata.get("ingestion_method", "manual_csv"), "error_message": run.error_message,
        "created_at": run.created_at, "started_at": run.started_at, "completed_at": run.completed_at}


@router.post("/render-jobs", status_code=202)
def launch_render_directory_job(payload: RenderJobInput, reviewer: str = Depends(require_identity_reviewer),
                                db: Session = Depends(get_db)):
    return start_render_job(db, payload, reviewer)


@router.get("/status", dependencies=[Depends(require_identity_reviewer)])
def overture_status(db: Session = Depends(get_db)):
    counts = dict(db.query(OvertureCandidate.outcome, func.count(OvertureCandidate.id)).group_by(OvertureCandidate.outcome).all())
    latest = db.query(OvertureImportRun).order_by(OvertureImportRun.id.desc()).first()
    last_check = db.query(AuditEvent).filter(AuditEvent.entity_type == "overture_feed").order_by(AuditEvent.id.desc()).first()
    published = db.query(Branch).join(Provider).filter(Branch.status == "published", Provider.status == "published")
    council_source = exists().where(SourceObservation.branch_id == Branch.id,
        SourceObservation.source_type == COUNCIL_VENUE_SOURCE, SourceObservation.review_status == "accepted")
    overture_source = exists().where(OvertureCandidate.branch_id == Branch.id,
        OvertureCandidate.provider_id == Branch.provider_id)
    total_published = published.count()
    council_published = published.filter(council_source).count()
    overture_published = published.filter(overture_source, not_(council_source)).count()
    published_candidate = exists().where(Branch.id == OvertureCandidate.branch_id,
        Branch.provider_id == OvertureCandidate.provider_id, Branch.status == "published",
        Provider.id == Branch.provider_id, Provider.status == "published")
    inventory = {
        "published": total_published,
        "overture": overture_published, "council": council_published,
        "other": total_published - overture_published - council_published,
        "drafts": db.query(Branch).join(Provider).filter(
            Branch.status == "draft", Provider.status.in_(["draft", "published"])).count(),
        "publication_holds": db.query(OvertureCandidate).filter(
            OvertureCandidate.assessment["publication_gate"]["status"].as_string() == "held",
            not_(published_candidate)).count(),
    }
    return {"pipeline_enabled": True, "render_jobs_available": render_jobs_available(), "directory_inventory": inventory,
        "automatic_processing": settings.overture_auto_process,
        "new_listing_workflow_enabled": settings.new_listing_workflow_enabled,
        "automatic_enrichment_enabled": settings.overture_auto_process and settings.price_enrichment_enabled,
        "price_enrichment_enabled": settings.price_enrichment_enabled,
        "feed_enabled": settings.overture_feed_enabled,
        "scheduled_tasks_enabled": settings.overture_scheduled_tasks_enabled,
        "feed_schedule_enabled": settings.overture_feed_enabled and settings.overture_scheduled_tasks_enabled,
        "feed_schedule": f"Daily at {settings.overture_feed_daily_hour:02d}:{settings.overture_feed_daily_minute:02d} Europe/London",
        "last_feed_check": {"action": last_check.action, "detail": last_check.detail, "created_at": last_check.created_at} if last_check else None,
        "automatic_publication_enabled": settings.overture_auto_publish,
        "council_publication_enabled": settings.new_listing_workflow_enabled and settings.council_venue_auto_publish,
        "minimum_first_party_confidence": settings.auto_approval_min_confidence,
        "overture_confidence_used_as_approval_proof": False,
        "candidate_count": db.query(OvertureCandidate).count(), "outcomes": counts,
        "published_providers_from_overture": db.query(func.count(distinct(Provider.id))).join(OvertureCandidate, OvertureCandidate.provider_id == Provider.id).filter(OvertureCandidate.outcome == "auto_approved_published").scalar() or 0,
        "latest_import": _run_dict(latest, db) if latest else None}


@router.post("/imports", status_code=410)
def start_overture_import(reviewer: str = Depends(require_identity_reviewer)):
    """Retire caller-supplied candidate payloads; only the official Overture feed may ingest candidates."""
    raise HTTPException(
        status_code=410,
        detail="Manual candidate imports are disabled. Initial candidates are ingested only from the official Overture Places feed.",
    )


@router.post("/feed/check", status_code=202)
def check_overture_feed_now(reviewer: str = Depends(require_identity_reviewer)):
    if not settings.overture_feed_enabled:
        raise HTTPException(409, detail="Automatic Overture feed ingestion is disabled in configuration.")
    task = poll_latest_overture_release.delay()
    return {"status": "queued", "task_id": task.id, "message": "Checking Overture STAC for a new England-wide Places release."}


@router.post("/feed/prepare-new", status_code=202)
def prepare_new_listings(reviewer: str = Depends(require_identity_reviewer)):
    """Start the configured council and Overture lanes of the new-listing workflow."""
    if not settings.new_listing_workflow_enabled:
        raise HTTPException(409, "The local new-listing workflow is not configured.")
    overture_ready = (settings.overture_feed_enabled and settings.overture_auto_process
                      and settings.price_enrichment_enabled and not settings.overture_related_services_enabled)
    council_ready = settings.council_venue_auto_publish
    if not (overture_ready or council_ready):
        raise HTTPException(409, "New-listing processing is unavailable: check the feed, enrichment and publication settings.")
    if council_ready:
        from app.council_venue_tasks import publish_council_sources

        council_task = publish_council_sources.delay()
    else:
        council_task = None
    task = poll_latest_overture_release.delay() if overture_ready else None
    message = "Checking Overture and preparing new listings on the configured processing service."
    if council_task:
        message = ("Checking council venues and Overture for new listings." if task
                   else "Checking official council sources and publishing verified venues.")
    return {"status": "queued", "task_id": task.id if task else council_task.id,
            "council_task_id": council_task.id if council_task else None, "message": message}


@router.post("/feed/prepare-pilot", status_code=202)
def prepare_new_listing_pilot(reviewer: str = Depends(require_identity_reviewer)):
    """Start a capped Thurrock-area development pilot in the isolated environment."""
    if (not settings.new_listing_workflow_enabled or not settings.overture_feed_enabled
            or not settings.overture_auto_process or not settings.price_enrichment_enabled
            or settings.overture_related_services_enabled):
        raise HTTPException(409, "The isolated new-listing pilot is not configured safely.")
    task = poll_latest_overture_release.delay(pilot=True)
    return {"status": "queued", "task_id": task.id,
            "message": "Preparing a bounded pilot around Thurrock, with up to 50 source records."}


@router.post("/places/discover-identities", status_code=202)
def queue_place_identity_discovery(reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Check at most 25 held places or specialist branches against official sources."""
    from app.place_identity_discovery import discover_held_place_identities, place_identity_check_eligible
    if db.get_bind().dialect.name == 'postgresql':
        db.execute(text("SELECT pg_advisory_xact_lock(196512033)"))
    active = db.query(OvertureImportRun).filter(OvertureImportRun.status.in_(['queued', 'running'])).all()
    for run in active:
        if ((run.outcomes or {}).get('_meta') or {}).get('run_type') == 'place_identity_discovery':
            return {'run_id': run.id, 'status': run.status, 'message': 'A place identity check is already running.'}
    query = db.query(OvertureCandidate).filter(
        OvertureCandidate.outcome.in_(['exception_review', 'enrichment_approved']),
        OvertureCandidate.status == OvertureCandidate.outcome,
    )
    held = [
        candidate for candidate in query.order_by(OvertureCandidate.id)
        if (candidate.outcome == 'enrichment_approved' or _website_only_exception(candidate))
        and not (candidate.assessment or {}).get('duplicate_review')
        and place_identity_check_eligible(candidate, _overture_candidate_service_class(candidate))
    ]
    held.sort(key=lambda c: (
        bool((c.first_party_evidence or {}).get('service_identity_last_check')
             or (c.first_party_evidence or {}).get('independent_place_identity')),
        c.id,
    ))
    ids = []
    for candidate in held:
        if not any(location_duplicate_matches(db, candidate).values()):
            ids.append(candidate.id)
            if len(ids) == 25:
                break
    if not ids:
        return {'status': 'empty', 'message': 'No places are waiting for an identity check.'}
    run = OvertureImportRun(status='queued', records_received=len(ids), records_processed=0,
        outcomes={'_meta': {'run_type': 'place_identity_discovery', 'ingestion_method': 'council_place_discovery',
                            'candidate_ids': ids, 'target_count': len(ids), 'requested_by': reviewer}})
    db.add(run); db.flush(); db.add(AuditEvent(entity_type='overture_import_run', entity_id=run.id,
        action='council_place_discovery_queued', actor=reviewer, detail={'candidate_count': len(ids)})); db.commit()
    try:
        run.celery_task_id = discover_held_place_identities.delay(run.id).id; db.commit()
    except Exception:
        run.status = 'failed'; run.error_message = 'Could not queue place identity discovery.'; db.commit()
        raise HTTPException(503, run.error_message)
    return {'run_id': run.id, 'status': run.status, 'message': f'Checking official evidence for {len(ids)} candidates.'}


@router.post("/process", status_code=202)
def queue_overture_processing(reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Start or return the full tracked run for every candidate awaiting enrichment."""
    if not settings.price_enrichment_enabled:
        raise HTTPException(409, "Price enrichment is disabled.")
    recent_runs = db.query(OvertureImportRun).filter(
        OvertureImportRun.status.in_(["queued", "running", "processing", "price_enrichment"]),
    ).order_by(OvertureImportRun.id.desc()).limit(30).all()
    active_run = next((run for run in recent_runs
        if ((run.outcomes or {}).get("_meta", {}) or {}).get("run_type") in {"enrichment_retry", "price_retry"}), None)
    if active_run:
        return {"status": active_run.status, "task_id": active_run.celery_task_id,
                "run_id": active_run.id, "candidates_queued": active_run.records_received,
                "message": "The full Overture enrichment run is already active."}

    candidates = db.query(OvertureCandidate).filter(
        OvertureCandidate.outcome.in_(["awaiting_enrichment", "exception_review"]),
        OvertureCandidate.status.in_(["awaiting_enrichment", "exception_review"]),
    ).order_by(OvertureCandidate.id.asc()).all()
    # Reassess all waiting candidates plus exceptions with at least one URL
    # supplied by Overture. The worker verifies those URLs and retains genuine
    # identity, source or location conflicts in the exception queue.
    terminal_price_states = {"completed", "no_prices_found", "blocked"}
    selected = []
    for candidate in candidates:
        if (not _core_overture_candidate(candidate)
                and _overture_candidate_service_class(candidate, include_related=True) != "service_category_conflict"):
            continue
        if candidate.outcome == "awaiting_enrichment":
            selected.append(candidate)
            continue
        if not _overture_website_urls(effective_overture_record(candidate)):
            continue
        price_state = dict((candidate.first_party_evidence or {}).get("pricing_enrichment") or {}).get("status")
        if price_state in terminal_price_states:
            continue
        selected.append(candidate)
    candidate_ids = [candidate.id for candidate in selected]
    if not candidate_ids:
        return {"status": "empty", "task_id": None, "run_id": None, "candidates_queued": 0,
                "message": "No Overture candidates are waiting for enrichment."}
    for candidate in selected:
        candidate.last_checked_at = None
    initial_batches = min(
        OVERTURE_ENRICHMENT_FANOUT,
        max(1, (len(candidate_ids) + OVERTURE_ENRICHMENT_BATCH_SIZE - 1) // OVERTURE_ENRICHMENT_BATCH_SIZE),
    )
    run = OvertureImportRun(
        status="queued", records_received=len(candidate_ids), records_processed=0,
        outcomes={"_meta": {"ingestion_method": "manual_enrichment_retry",
            "run_type": "enrichment_retry", "candidate_ids": candidate_ids,
            "target_count": len(candidate_ids), "requested_by": reviewer,
            "processing_batches_queued": initial_batches,
            "pricing_enrichment_queued": 0, "pricing_enrichment_terminal": 0,
            "pricing_enrichment_outcomes": {}}},
    )
    db.add(run)
    db.flush()
    db.add(AuditEvent(
        entity_type="overture_import_run",
        entity_id=run.id,
        action="full_overture_enrichment_run_queued",
        actor=reviewer,
        detail={"candidate_count": len(candidate_ids), "url_bearing_exceptions_included": sum(
            1 for candidate in selected if candidate.outcome == "exception_review"
        ), "run_type": "enrichment_retry"},
    ))
    db.commit()
    try:
        tasks = [
            process_overture_candidates.delay(run.id, OVERTURE_ENRICHMENT_BATCH_SIZE)
            for _ in range(initial_batches)
        ]
        run.celery_task_id = tasks[0].id
        db.commit()
    except Exception as exc:
        db.rollback()
        failed_run = db.get(OvertureImportRun, run.id)
        if failed_run:
            failed_run.status = "failed"
            failed_run.error_message = f"Could not enqueue enrichment worker: {str(exc)[:500]}"
            failed_run.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise HTTPException(503, "Could not enqueue the Overture enrichment run.") from exc
    return {"status": "queued", "task_id": run.celery_task_id, "run_id": run.id,
            "candidates_queued": len(candidate_ids),
            "tasks_dispatched": len(tasks),
            "message": f"Queued a full enrichment run for {len(candidate_ids)} Overture candidates."}


@router.get("/imports", dependencies=[Depends(require_identity_reviewer)])
def list_overture_imports(limit: int = 20, db: Session = Depends(get_db), include_activity: bool = False,
                          history_source: Literal["environment", "laptop"] = "environment"):
    limit = min(max(limit, 1), 100)
    if history_source == "laptop":
        finished = AuditEvent.detail["completed_at"].as_string()
        history = (db.query(AuditEvent.id, AuditEvent.detail).filter_by(action=RUN_HISTORY_ACTION)
                   .order_by(finished.desc(), AuditEvent.id.desc()).limit(limit))
        return {"items": [LaptopRun.model_validate(detail).history_item(audit_id) for audit_id, detail in history]}

    if include_activity:
        reconcile_render_jobs(db)
    active_states = ["queued", "running", "processing", "price_enrichment"]
    running = db.query(OvertureImportRun).filter(OvertureImportRun.status.in_(active_states)).order_by(OvertureImportRun.id.desc()).all()
    recent = db.query(OvertureImportRun).filter(~OvertureImportRun.status.in_(active_states))
    if not include_activity:
        return {"items": [_run_dict(row, db) for row in running + recent.order_by(OvertureImportRun.id.desc()).limit(limit).all()]}

    run_time = func.coalesce(OvertureImportRun.completed_at, OvertureImportRun.started_at, OvertureImportRun.created_at)
    timeline = [(stamp, _run_dict(row, db)) for row, stamp in
                recent.add_columns(run_time).order_by(run_time.desc(), OvertureImportRun.id.desc()).limit(limit)]
    actions = {
        "overture_handoff_published": "overture_publication_event",
        "new_listing_handoff_imported": "listing_handoff",
        "council_venue_handoff_imported": "council_handoff",
        "council_venue_published": "council_publication_event",
    }
    # Historical handoffs and reviewer publications have audit timestamps but no run ID.
    # Roll up by London calendar day without inferring batch boundaries or durations.
    recorded = AuditEvent.created_at
    day = func.date(func.timezone("Europe/London", recorded)) if db.get_bind().dialect.name == "postgresql" else func.date(recorded)
    latest = func.max(recorded)
    summaries = (db.query(AuditEvent.action, func.max(AuditEvent.id).label("id"),
                          func.min(recorded).label("first_recorded"), latest.label("last_recorded"),
                          func.count().label("event_count"))
                 .filter(AuditEvent.action.in_(actions), AuditEvent.actor != "system:council_publication")
                 .group_by(day, AuditEvent.action)
                 .order_by(latest.desc(), func.max(AuditEvent.id).desc()).limit(limit))
    timeline.extend((summary.last_recorded, {
        "id": summary.id, "activity_type": actions[summary.action], "status": "recorded",
        "created_at": summary.last_recorded, "first_recorded_at": summary.first_recorded,
        "records_received": summary.event_count, "records_processed": summary.event_count,
    }) for summary in summaries)
    timeline.sort(key=lambda item: item[0], reverse=True)
    return {"items": [_run_dict(row, db) for row in running] + [row for _, row in timeline[:limit]]}


@router.post("/pricing-enrichment/queue-approved")
def queue_approved_candidates_for_pricing(
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Idempotently mark already-approved, linked Overture candidates for price enrichment.

    This endpoint only writes queue metadata. It does not fetch websites or prices.
    """
    result = queue_approved_overture_candidates_for_pricing(db, requested_by=reviewer)
    db.add(AuditEvent(
        entity_type="pricing_enrichment_queue",
        entity_id=0,
        action="approved_candidate_backfill_completed",
        detail=result,
        actor=reviewer,
    ))
    db.commit()
    dispatched = dispatch_queued_price_enrichment(result.get("queued_candidate_ids") or [])
    return {"status": "completed", **result,
            "tasks_dispatched": dispatched,
            "message": "Verified first-party Overture websites linked to funeral-director records are marked for price enrichment, independent of publication status."}


@router.post("/pricing-enrichment/retry-failed", status_code=202)
def retry_failed_price_enrichment(
    payload: FailedPriceRetryPayload,
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Retry failed price tasks from a tracked Overture enrichment run."""
    if not settings.price_enrichment_enabled:
        raise HTTPException(409, "Price enrichment is disabled.")
    source_run = db.get(OvertureImportRun, payload.source_run_id)
    if source_run is None:
        raise HTTPException(404, "Source enrichment run not found.")
    source_meta = dict(((source_run.outcomes or {}).get("_meta") or {}))
    source_ids = [int(value) for value in source_meta.get("candidate_ids") or []]
    if source_meta.get("run_type") in {"new_listing_scan", "new_listing_pilot"}:
        source_ids = [row[0] for row in db.query(OvertureCandidate.id)
            .filter(OvertureCandidate.last_import_run_id == source_run.id).all()]
    if source_meta.get("run_type") not in {"enrichment_retry", "price_retry", "new_listing_scan", "new_listing_pilot"} or not source_ids:
        raise HTTPException(409, "Only a tracked Overture enrichment run can be used as the retry source.")

    active_runs = db.query(OvertureImportRun).filter(
        OvertureImportRun.status.in_(["queued", "running", "processing", "price_enrichment"]),
    ).order_by(OvertureImportRun.id.desc()).limit(30).all()
    if any(((row.outcomes or {}).get("_meta") or {}).get("run_type") == "price_retry" for row in active_runs):
        raise HTTPException(409, "A tracked price retry run is already active.")

    failed = []
    no_price_sample = []
    for candidate in db.query(OvertureCandidate).filter(OvertureCandidate.id.in_(source_ids)).order_by(OvertureCandidate.id.asc()).all():
        marker = dict(((candidate.first_party_evidence or {}).get("pricing_enrichment") or {}))
        if (marker.get("status") == "failed"
                and int(marker.get("overture_run_id") or 0) == source_run.id):
            failed.append(candidate)
        elif (payload.recheck_no_price_sample and marker.get("status") == "no_prices_found"
                and int(marker.get("overture_run_id") or 0) == source_run.id
                and not marker.get("fetch_diagnostics")):
            no_price_sample.append(candidate)
    no_price_sample = no_price_sample[:5]
    candidates_to_retry = failed + no_price_sample
    if not candidates_to_retry:
        raise HTTPException(409, "No failed price tasks remain in that run.")

    retry_run = OvertureImportRun(
        status="price_enrichment", records_received=len(candidates_to_retry), records_processed=0,
        started_at=datetime.now(timezone.utc),
        outcomes={"_meta": {
            "ingestion_method": "manual_price_retry", "run_type": "price_retry",
            "candidate_ids": [candidate.id for candidate in candidates_to_retry],
            "target_count": len(candidates_to_retry), "source_run_id": source_run.id,
            "requested_by": reviewer, "pricing_enrichment_queued": len(candidates_to_retry),
            "pricing_enrichment_terminal": 0, "pricing_enrichment_outcomes": {},
        }},
    )
    db.add(retry_run)
    db.flush()
    queued_ids = []
    prior_errors = Counter()
    for candidate in candidates_to_retry:
        old_marker = dict(((candidate.first_party_evidence or {}).get("pricing_enrichment") or {}))
        prior_error = str(old_marker.get("last_error") or "unknown failure")[:500]
        prior_errors[prior_error.split(":", 1)[0]] += 1
        if queue_overture_candidate_for_pricing(
            db, candidate, trigger="retry_failed_price_enrichment",
            requested_by=reviewer, run_id=retry_run.id,
            force_retry=(old_marker.get("status") == "no_prices_found"),
        ):
            evidence = dict(candidate.first_party_evidence or {})
            marker = dict(evidence.get("pricing_enrichment") or {})
            marker.update({"retry_of_run_id": source_run.id, "previous_error": prior_error})
            evidence["pricing_enrichment"] = marker
            candidate.first_party_evidence = evidence
            queued_ids.append(candidate.id)
    if not queued_ids:
        db.rollback()
        raise HTTPException(409, "Failed price tasks changed before they could be queued.")
    retry_run.records_received = len(queued_ids)
    retry_run.outcomes = {"_meta": {
        **dict((retry_run.outcomes or {}).get("_meta") or {}),
        "candidate_ids": queued_ids, "target_count": len(queued_ids),
        "pricing_enrichment_queued": len(queued_ids),
        "previous_failure_classes": dict(prior_errors),
    }}
    db.add(AuditEvent(
        entity_type="overture_import_run", entity_id=retry_run.id,
        action="failed_price_enrichment_retry_queued", actor=reviewer,
        detail={"source_run_id": source_run.id, "candidate_count": len(queued_ids),
                "previous_failure_classes": dict(prior_errors)},
    ))
    db.commit()
    dispatched = 0
    for offset in range(0, len(queued_ids), 100):
        dispatched += dispatch_queued_price_enrichment(queued_ids[offset:offset + 100], max_tasks=100)
    if not dispatched:
        retry_run.status = "failed"
        retry_run.error_message = "No price tasks could be dispatched."
        retry_run.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(503, "Price retry run was created but tasks could not be dispatched.")
    return {"status": retry_run.status, "run_id": retry_run.id,
            "source_run_id": source_run.id, "candidates_queued": len(queued_ids),
            "no_price_sample_rechecked": min(len(no_price_sample), max(0, len(queued_ids) - len(failed))),
            "tasks_dispatched": dispatched, "previous_failure_classes": dict(prior_errors),
            "message": f"Queued {dispatched} price tasks in tracked retry run #{retry_run.id}."}


@router.post("/pricing-enrichment/reprocess", status_code=202)
def reprocess_eligible_price_enrichment(
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Run the current deterministic parser again for every eligible linked candidate."""
    if not settings.price_enrichment_enabled:
        raise HTTPException(409, "Price enrichment is disabled.")
    active_runs = db.query(OvertureImportRun).filter(
        OvertureImportRun.status.in_(["queued", "running", "processing", "price_enrichment"]),
    ).order_by(OvertureImportRun.id.desc()).limit(50).all()
    if any(((row.outcomes or {}).get("_meta") or {}).get("run_type") in {"enrichment_retry", "price_retry"}
           for row in active_runs):
        raise HTTPException(409, "A tracked Overture enrichment or price retry run is already active.")

    candidates = (
        db.query(OvertureCandidate)
        .join(Provider, Provider.id == OvertureCandidate.provider_id)
        .filter(Provider.provider_type.in_(set(OVERTURE_IMPORT_SERVICE_TYPES.values())))
        .order_by(OvertureCandidate.id.asc())
        .all()
    )
    eligible = []
    for candidate in candidates:
        evidence = dict(candidate.first_party_evidence or {})
        marker = dict(evidence.get("pricing_enrichment") or {})
        if (evidence.get("website_url")
                and evidence.get("verification_status") == "reachable"
                and evidence.get("robots_allowed") is True
                and marker.get("status") not in {"queued", "in_progress"}):
            eligible.append(candidate)
    if not eligible:
        return {"status": "empty", "run_id": None, "candidates_queued": 0,
                "tasks_dispatched": 0, "message": "No linked Overture candidates currently have a verified, robots-permitted website."}

    run = OvertureImportRun(
        status="price_enrichment", records_received=len(eligible), records_processed=0,
        started_at=datetime.now(timezone.utc),
        outcomes={"_meta": {
            "ingestion_method": "manual_price_retry", "run_type": "price_retry",
            "candidate_ids": [candidate.id for candidate in eligible],
            "target_count": len(eligible), "requested_by": reviewer,
            "pricing_enrichment_queued": len(eligible), "pricing_enrichment_terminal": 0,
            "pricing_enrichment_outcomes": {}, "reprocess_all_eligible": True,
        }},
    )
    db.add(run)
    db.flush()
    queued_ids = []
    for candidate in eligible:
        if queue_overture_candidate_for_pricing(
            db, candidate, trigger="manual_parser_reprocess", requested_by=reviewer,
            run_id=run.id, force_retry=True,
        ):
            queued_ids.append(candidate.id)
    if not queued_ids:
        db.rollback()
        return {"status": "empty", "run_id": None, "candidates_queued": 0,
                "tasks_dispatched": 0, "message": "All eligible candidates became active before they could be queued."}
    metadata = dict((run.outcomes or {}).get("_meta") or {})
    metadata.update({"candidate_ids": queued_ids, "target_count": len(queued_ids),
                     "pricing_enrichment_queued": len(queued_ids)})
    run.records_received = len(queued_ids)
    run.outcomes = {"_meta": metadata}
    db.add(AuditEvent(
        entity_type="overture_import_run", entity_id=run.id,
        action="eligible_price_enrichment_reprocess_queued", actor=reviewer,
        detail={"candidate_count": len(queued_ids), "parser_version": PRICE_PARSER_VERSION},
    ))
    db.commit()
    dispatched = 0
    for offset in range(0, len(queued_ids), 100):
        dispatched += dispatch_queued_price_enrichment(queued_ids[offset:offset + 100], max_tasks=100)
    if not dispatched:
        run.status = "failed"
        run.error_message = "No reprocess price tasks could be dispatched."
        run.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(503, "Price reprocess run was created but tasks could not be dispatched.")
    return {"status": run.status, "run_id": run.id, "candidates_queued": len(queued_ids),
            "tasks_dispatched": dispatched,
            "message": f"Queued {dispatched} eligible candidates for tracked reprocessing with parser {PRICE_PARSER_VERSION}."}


@router.post("/pricing-enrichment/run-queued", status_code=202)
def run_queued_price_enrichment(
    limit: int = 50,
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Start a bounded batch of queued price extractions when the feature is enabled."""
    if not settings.price_enrichment_enabled:
        raise HTTPException(409, "Price enrichment is disabled.")
    candidates = (
        db.query(OvertureCandidate)
        .join(Provider, Provider.id == OvertureCandidate.provider_id)
        .filter(
            Provider.provider_type.in_(set(OVERTURE_IMPORT_SERVICE_TYPES.values())),
        )
        .order_by(OvertureCandidate.id.asc())
        .all()
    )
    page_size = min(max(int(limit), 1), 100)
    queued_ids = [
        row.id for row in candidates
        if (dict(row.first_party_evidence or {}).get("pricing_enrichment") or {}).get("status") == "queued"
    ][:page_size]
    dispatched = dispatch_queued_price_enrichment(queued_ids, max_tasks=page_size)
    return {"status": "queued" if dispatched else "empty",
            "candidate_ids": queued_ids[:page_size], "tasks_dispatched": dispatched,
            "batch_limit": page_size}


@router.get("/pricing-enrichment/queue")
def list_pricing_enrichment_queue(
    status: str = "queued",
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """List candidate price-enrichment state and extracted-price counts."""
    rows = (
        db.query(OvertureCandidate, Provider)
        .join(Provider, Provider.id == OvertureCandidate.provider_id)
        .filter(
            Provider.provider_type.in_(set(OVERTURE_IMPORT_SERVICE_TYPES.values())),
        )
        .order_by(OvertureCandidate.updated_at.desc(), OvertureCandidate.id.desc())
        .all()
    )
    queued = []
    for row, provider in rows:
        metadata = dict(row.first_party_evidence or {}).get("pricing_enrichment") or {}
        if status == "all" and not metadata:
            continue
        current_status = str(metadata.get("status") or "not_requested")
        if status != "all" and current_status != status:
            continue
        queued.append({
            "candidate_id": row.id,
            "gers_id": row.gers_id,
            "candidate_name": row.candidate_name,
            "postcode": row.postcode,
            "provider_id": row.provider_id,
            "provider_status": provider.status,
            "branch_id": row.branch_id,
            "status": current_status,
            "trigger": metadata.get("trigger"),
            "requested_at": metadata.get("requested_at"),
            "requested_by": metadata.get("requested_by"),
            "attempt_count": metadata.get("attempt_count", 0),
            "website_url": (row.first_party_evidence or {}).get("website_url"),
            "last_error": metadata.get("last_error"),
            "permission_id": metadata.get("permission_id"),
            "pages_checked": metadata.get("pages_checked", 0),
            "pages_attempted": (metadata.get("fetch_diagnostics") or {}).get("pages_attempted", 0),
            "pages_fetched": (metadata.get("fetch_diagnostics") or {}).get("pages_fetched", 0),
            "pages_skipped": (metadata.get("fetch_diagnostics") or {}).get("pages_skipped", {}),
            "robots_check_error": (metadata.get("fetch_diagnostics") or {}).get("robots_check_error"),
            "redirects_followed": (metadata.get("fetch_diagnostics") or {}).get("redirects_followed", 0),
            "linked_external_pdfs": (metadata.get("fetch_diagnostics") or {}).get("linked_external_pdfs", 0),
            "prices_extracted": metadata.get("prices_extracted", 0),
            "parser_version": metadata.get("parser_version"),
            "completed_at": metadata.get("completed_at"),
        })
    start = max(0, offset)
    page_size = min(max(1, limit), 500)
    return {"count": len(queued), "items": queued[start:start + page_size],
            "limit": page_size, "offset": start, "status": status}


def _enrichment_approval_availability(candidate):
    if candidate.outcome != 'exception_review':
        return {'available': False, 'reason': None}
    row = _normalised_assessment_row(effective_overture_record(candidate))
    evidence = candidate.first_party_evidence or {}
    if _overture_candidate_service_class(candidate) not in OVERTURE_IMPORT_SERVICE_TYPES:
        return {'available': False, 'reason': 'Confirm the service category before approving enrichment.'}
    url = row.get('website')
    if not url or _is_non_first_party_url(url):
        return {'available': False, 'reason': 'A suitable Overture-supplied first-party website is required.'}
    if not is_valid_uk_postcode(row.get('postcode') or candidate.postcode):
        return {'available': False, 'reason': 'Confirm a valid UK postcode before approving enrichment.'}
    if not (row.get('address_line_1') or row.get('address')) or not (row.get('town_city') or row.get('town') or row.get('locality')):
        return {'available': False, 'reason': 'Confirm the street address and locality before approving enrichment.'}
    reasons = set(str((candidate.assessment or {}).get('reasons') or '').split(';'))
    if reasons & {'existing_provider_or_branch_conflict', 'possible_same_name_postcode_match', 'overture_coordinate_conflict'}:
        return {'available': False, 'reason': 'Resolve the possible duplicate or location conflict before approving enrichment.'}
    if evidence.get('verification_status') != 'reachable' or evidence.get('robots_allowed') is not True:
        return {'available': False, 'reason': 'The website must pass availability and access checks before enrichment can proceed.'}
    return {'available': True, 'reason': None}


def _correction_available(candidate):
    return (candidate.status in {"awaiting_enrichment", "exception_review", "enrichment_approved"}
            and candidate.outcome != "auto_approved_published"
            and not candidate.provider_id and not candidate.branch_id
            and not (candidate.assessment or {}).get("duplicate_review"))


@router.post("/candidates/{candidate_id}/verify-place-location", status_code=202)
def queue_place_location_verification(candidate_id: int, payload: PlaceLocationEvidencePayload | None = None,
                                     db: Session = Depends(get_db)):
    """Queue a bounded lookup using source URLs, with the worker deriving the fields."""
    if db.get(OvertureCandidate, candidate_id) is None:
        raise HTTPException(404, "Overture candidate not found.")
    try:
        task = verify_overture_place_location.delay(candidate_id,
            str(payload.council_url) if payload and payload.council_url else "",
            str(payload.operator_url) if payload and payload.operator_url else "")
    except Exception as exc:
        raise HTTPException(503, "Could not queue place location verification.") from exc
    return {"status": "queued", "task_id": task.id, "candidate_id": candidate_id}


def _correction_values(candidate):
    row = _normalised_assessment_row(effective_overture_record(candidate))
    return {field: row.get(field) for field in CorrectionFields.model_fields}


def _queue_corrected_candidate(candidate_id):
    try:
        process_overture_candidates.delay(None, 1, candidate_id)
    except Exception:
        return {"status": "awaiting_reassessment",
                "message": "Correction saved. Reassessment could not be queued. Use Reassess correction to retry."}
    return {"status": "queued_for_reassessment", "message": "Correction saved and queued for reassessment."}


@router.post("/candidates/{candidate_id}/corrections", status_code=202)
def approve_candidate_correction(candidate_id: int, payload: CandidateCorrectionPayload,
                                 reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    candidate = db.query(OvertureCandidate).filter_by(id=candidate_id).with_for_update().one_or_none()
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    if not _correction_available(candidate):
        raise HTTPException(409, "This candidate is processing, linked, published, or outside the correction workflow.")
    previous = candidate.approved_corrections or {}
    if payload.expected_revision != previous.get("revision", 0):
        raise HTTPException(409, "The correction has changed. Refresh the queue and review it again.")
    if payload.expected_source_observation_id != candidate.source_observation_id:
        raise HTTPException(409, "The Overture source observation has changed. Refresh the queue and review it again.")
    if payload.source_url.scheme != "https" or payload.source_url.username or payload.source_url.password:
        raise HTTPException(422, "Enter a public HTTPS evidence URL.")

    values = payload.fields.model_dump(exclude_none=True)
    if ("latitude" in values) != ("longitude" in values):
        raise HTTPException(422, "Enter both latitude and longitude to correct the point.")
    if "postcode" in values:
        postcode = "".join(values["postcode"].upper().split())
        if not is_valid_uk_postcode(postcode):
            raise HTTPException(422, "Enter a valid UK postcode.")
        values["postcode"] = f"{postcode[:-3]} {postcode[-3:]}"
    current = _normalised_assessment_row(effective_overture_record(candidate))
    if not any(current.get(field) != value for field, value in values.items()):
        raise HTTPException(422, "Enter at least one changed field.")

    original = _normalised_assessment_row(candidate.raw_data or {})
    provenance = {"source_url": str(payload.source_url), "reason": payload.reason, "reviewer": reviewer,
                  "reviewed_at": datetime.now(timezone.utc).isoformat(), "source_release": candidate.source_release,
                  "source_observation_id": candidate.source_observation_id}
    changes = {field: {"value": value, "original_value": original.get(field), **provenance}
               for field, value in values.items()}
    revision = payload.expected_revision + 1
    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id, action="field_correction_approved",
                      actor=reviewer, detail={"revision": revision, "gers_id": candidate.gers_id, "fields": changes,
                                              "previous_values": {field: current.get(field) for field in values},
                                              "previous_assessment": candidate.assessment,
                                              "previous_first_party_evidence": candidate.first_party_evidence}))
    candidate.approved_corrections = {"revision": revision, "fields": {**previous.get("fields", {}), **changes}}
    candidate.candidate_name = values.get("name", candidate.candidate_name)
    candidate.postcode = values.get("postcode", candidate.postcode)
    candidate.status = candidate.outcome = "awaiting_enrichment"
    candidate.assessment = {"reasons": "candidate_correction_requires_reassessment"}
    candidate.first_party_evidence = {}
    candidate.last_checked_at = None
    db.commit()
    return {"candidate_id": candidate_id, "revision": revision, **_queue_corrected_candidate(candidate_id)}


@router.post("/candidates/{candidate_id}/reassess-correction", status_code=202)
def reassess_candidate_correction(candidate_id: int, db: Session = Depends(get_db)):
    candidate = db.get(OvertureCandidate, candidate_id)
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    if not candidate.approved_corrections or candidate.status != "awaiting_enrichment" or candidate.last_checked_at is not None:
        raise HTTPException(409, "This candidate has no pending correction to reassess.")
    result = _queue_corrected_candidate(candidate_id)
    if result["status"] == "awaiting_reassessment":
        result["message"] = "Reassessment could not be queued. Try again when the worker queue is available."
    return result


@router.get("/candidates", dependencies=[Depends(require_identity_reviewer)])
def list_overture_candidates(outcome: str | None = None, limit: int = 100, offset: int = 0,
                             queue: str | None = None, q: str | None = None,
                             reason: str | None = None, reason_mode: str = "include",
                             archive_state: str = 'active', service_types: str | None = None,
                             db: Session = Depends(get_db), export_csv: bool = False):
    query = db.query(OvertureCandidate)
    if queue not in (None, "review", "publication_held", "enrichment", "publication"):
        raise HTTPException(400, "Unknown candidate queue")
    if archive_state not in {'active', 'archived'}:
        raise HTTPException(400, 'Unknown archive state')
    if reason_mode not in {"include", "exclude"}:
        raise HTTPException(400, "Unknown reason filter mode")
    if service_types:
        selected = set(service_types.split(','))
        allowed = {'cemetery', 'crematorium', 'funeral_director_candidate', 'direct_cremation_provider', 'repatriation_specialist', 'woodland_burial'}
        if not selected <= allowed:
            raise HTTPException(400, 'Unknown location type')
        stored_class = OvertureCandidate.assessment['service_class'].as_string()
        missing_class = query.filter(stored_class.is_(None)).all()
        natural_terms = ('woodland burial', 'woodlands burial', 'woodland cemetery', 'natural burial', 'green burial', 'burial meadow')
        def fallback_match(candidate):
            classification = _overture_candidate_service_class(candidate)
            return classification in selected or ('woodland_burial' in selected and classification == 'cemetery'
                and any(term in candidate.candidate_name.lower() for term in natural_terms))
        fallback_ids = [candidate.id for candidate in missing_class if fallback_match(candidate)]
        conditions = [stored_class.in_(selected), OvertureCandidate.id.in_(fallback_ids)]
        if 'woodland_burial' in selected:
            conditions.append(and_(stored_class == 'cemetery', or_(*(OvertureCandidate.candidate_name.ilike(f'%{term}%') for term in natural_terms))))
        query = query.filter(or_(*conditions))
    if reason:
        if not re.fullmatch(r"[a-z0-9_]{1,100}", reason):
            raise HTTPException(400, "Invalid reason filter")
        reason_matches = func.coalesce(cast(OvertureCandidate.assessment, String), "").ilike(f"%{reason}%")
        query = query.filter(reason_matches if reason_mode == "include" else ~reason_matches)
    publication_held = OvertureCandidate.assessment["publication_gate"]["status"].as_string() == "held"
    if queue == "publication_held":
        query = query.filter(publication_held)
    elif queue == "review":
        query = query.filter(or_(OvertureCandidate.outcome.in_(["exception_review", "awaiting_enrichment"]), publication_held))
    elif queue in {'enrichment', 'publication'}:
        archived = exists().where(CandidateReviewArchive.candidate_id == OvertureCandidate.id, CandidateReviewArchive.queue == queue)
        published_listing = exists().where(Branch.id == OvertureCandidate.branch_id,
            Branch.provider_id == OvertureCandidate.provider_id, Branch.status == 'published',
            Provider.id == OvertureCandidate.provider_id, Provider.status == 'published')
        if archive_state == 'archived':
            query = query.filter(archived, published_listing if queue == 'enrichment' else not_(published_listing))
        else:
            query = query.filter(not_(archived))
            if queue == 'enrichment':
                price_status = OvertureCandidate.first_party_evidence['pricing_enrichment']['status'].as_string()
                query = query.filter(published_listing, or_(OvertureCandidate.outcome.in_(['exception_review', 'awaiting_enrichment']), price_status.in_(['failed', 'blocked', 'review_required'])))
            else:
                query = query.filter(not_(published_listing), or_(
                    publication_held,
                    OvertureCandidate.assessment["publication_gate"]["reason"].as_string() == "awaiting_publication_check",
                    OvertureCandidate.outcome.in_(["exception_review", "awaiting_enrichment"]),
                ))
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(or_(OvertureCandidate.candidate_name.ilike(term), OvertureCandidate.postcode.ilike(term),
                                 OvertureCandidate.gers_id.ilike(term), cast(OvertureCandidate.assessment, String).ilike(term)))
    if outcome:
        query = query.filter(OvertureCandidate.outcome == outcome)
    ordered = query.order_by(OvertureCandidate.candidate_name.asc(), OvertureCandidate.id.asc())
    if export_csv:
        fields = ("Candidate ID", "Name", "Postcode", "GERS ID", "Service category", "Outcome",
                  "Candidate status", "Listing status", "Publication check", "Publication blockers",
                  "Assessment reasons", "Price check", "Branch ID", "Provider ID", "Source website", "Last checked")
        published = exists().where(Branch.id == OvertureCandidate.branch_id,
            Branch.provider_id == OvertureCandidate.provider_id, Branch.status == "published",
            Provider.id == OvertureCandidate.provider_id, Provider.status == "published")
        buffer = StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(fields)

        def spreadsheet_cell(value):
            if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@"))
                                           or value.startswith(("\t", "\r", "\n"))):
                return "'" + value
            return value

        for row, is_public in ordered.add_columns(published.label("is_public")).yield_per(500):
            assessment = row.assessment or {}
            gate = assessment.get("publication_gate") or {}
            evidence = row.first_party_evidence or {}
            values = (row.id, row.candidate_name, row.postcode, row.gers_id, assessment.get("service_class"),
                      row.outcome, row.status, "Published" if is_public else "Not published",
                      gate.get("status"), " | ".join(map(str, gate.get("reasons") or [])),
                      assessment.get("reasons"), (evidence.get("pricing_enrichment") or {}).get("status"),
                      row.branch_id, row.provider_id,
                      evidence.get("website_url") or _normalised_assessment_row(dict(row.raw_data or {})).get("website"),
                      row.last_checked_at.isoformat() if row.last_checked_at else None)
            writer.writerow(spreadsheet_cell(value) for value in values)
        filename = f"waylanta-{queue or 'candidates'}-{archive_state}.csv"
        return Response("\ufeff" + buffer.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})

    total = query.count()
    rows = ordered.offset(max(0, offset)).limit(min(max(1, limit), 500)).all()
    archive_rows = {a.candidate_id: a for a in db.query(CandidateReviewArchive).filter(
        CandidateReviewArchive.candidate_id.in_([r.id for r in rows]), CandidateReviewArchive.queue == queue).all()} if queue in {'enrichment', 'publication'} else {}
    linked_branches = {b.id: b for b in db.query(Branch).filter(Branch.id.in_([r.branch_id for r in rows if r.branch_id])).all()}
    linked_providers = {p.id: p for p in db.query(Provider).filter(Provider.id.in_([r.provider_id for r in rows if r.provider_id])).all()}
    return {"count": total, "items": [{"id": row.id, "gers_id": row.gers_id,
        "candidate_name": row.candidate_name, "postcode": row.postcode,
        "approved_corrections": row.approved_corrections,
        "source_observation_id": row.source_observation_id,
        "correction_available": _correction_available(row),
        "correction_values": _correction_values(row) if _correction_available(row) else None,
        "correction_pending": bool(row.approved_corrections and row.status == "awaiting_enrichment" and row.last_checked_at is None),
        "status": row.status, "outcome": row.outcome, "assessment": row.assessment,
        "overture_website_url": _normalised_assessment_row(dict(row.raw_data or {})).get("website"),
        "first_party_evidence": row.first_party_evidence,
        "pricing_enrichment": (row.first_party_evidence or {}).get("pricing_enrichment", {"status": "not_requested"}),
        "provider_id": row.provider_id,
        "branch_id": row.branch_id, "last_checked_at": row.last_checked_at,
        "listing_status": ('published' if row.branch_id in linked_branches and row.provider_id in linked_providers
                           and linked_branches[row.branch_id].provider_id == row.provider_id
                           and linked_branches[row.branch_id].status == 'published' and linked_providers[row.provider_id].status == 'published'
                           else 'not_published'),
        "enrichment_approval_action": _enrichment_approval_availability(row),
        "archive": ({"reason": archive_rows[row.id].reason, "actor": archive_rows[row.id].actor,
                     "created_at": archive_rows[row.id].created_at} if row.id in archive_rows else None)} for row in rows]}


@router.post('/candidates/archive')
def archive_candidates(payload: CandidateArchivePayload, reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    if payload.queue not in {'enrichment', 'publication'} or payload.action not in {'archive', 'unarchive'}:
        raise HTTPException(400, 'Invalid queue or action')
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(400, 'Please provide a reason of at least three characters')
    ids = sorted(set(payload.candidate_ids))
    if any(i <= 0 for i in ids):
        raise HTTPException(400, 'Invalid candidate ID')
    candidates = db.query(OvertureCandidate).filter(OvertureCandidate.id.in_(ids)).with_for_update().all()
    if len(candidates) != len(ids):
        raise HTTPException(404, 'One or more candidates no longer exist; no changes were made')
    current = {row.candidate_id: row for row in db.query(CandidateReviewArchive).filter(CandidateReviewArchive.candidate_id.in_(ids), CandidateReviewArchive.queue == payload.queue).all()}
    if any((c.id in current) != (payload.action == 'unarchive') for c in candidates):
        raise HTTPException(409, 'The selection has changed. Refresh the queue and try again; no changes were made')
    if payload.action == 'archive':
        for candidate in candidates:
            branch = db.get(Branch, candidate.branch_id) if candidate.branch_id else None
            provider = db.get(Provider, candidate.provider_id) if candidate.provider_id else None
            published = bool(branch and provider and branch.provider_id == provider.id and branch.status == 'published' and provider.status == 'published')
            if payload.queue == 'enrichment':
                price_status = ((candidate.first_party_evidence or {}).get('pricing_enrichment') or {}).get('status')
                eligible = published and (candidate.outcome in {'exception_review', 'awaiting_enrichment'} or price_status in {'failed', 'blocked', 'review_required'})
            else:
                gate = (candidate.assessment or {}).get('publication_gate') or {}
                eligible = not published and (gate.get('status') == 'held' or candidate.outcome in {'exception_review', 'awaiting_enrichment'})
            if not eligible:
                raise HTTPException(409, 'A selected candidate is no longer in this queue. Refresh and try again; no changes were made')
    for candidate in candidates:
        if payload.action == 'archive':
            db.add(CandidateReviewArchive(candidate_id=candidate.id, queue=payload.queue, reason=reason, actor=reviewer))
        else:
            db.delete(current[candidate.id])
        db.add(AuditEvent(entity_type='overture_candidate', entity_id=candidate.id,
                          action='review_queue_' + payload.action, actor=reviewer,
                          detail={'queue': payload.queue, 'reason': reason}))
    db.commit()
    return {'count': len(ids), 'message': f'{len(ids)} candidate(s) {"archived" if payload.action == "archive" else "restored"}.'}


@router.post("/candidates/{candidate_id}/resolve-duplicate")
def resolve_candidate_duplicate(candidate_id: int, payload: DuplicateResolutionPayload,
                                reviewer: str = Depends(require_identity_reviewer), db: Session = Depends(get_db)):
    """Record a reviewer-confirmed duplicate without deleting Overture lineage."""
    if candidate_id == payload.canonical_candidate_id:
        raise HTTPException(422, "A candidate cannot duplicate itself.")
    ids = sorted([candidate_id, payload.canonical_candidate_id])
    rows = db.query(OvertureCandidate).filter(OvertureCandidate.id.in_(ids)).order_by(OvertureCandidate.id).with_for_update().all()
    if len(rows) != 2:
        raise HTTPException(404, "Candidate or canonical candidate not found.")
    by_id = {row.id: row for row in rows}
    candidate, canonical = by_id[candidate_id], by_id[payload.canonical_candidate_id]
    if candidate.outcome == 'auto_approved_published' or candidate.provider_id or candidate.branch_id:
        raise HTTPException(409, "A linked or published candidate requires separate review.")
    if candidate.status == 'processing':
        raise HTTPException(409, "Wait for the candidate reassessment to finish before linking a duplicate.")
    if (candidate.assessment or {}).get('duplicate_review') or (canonical.assessment or {}).get('duplicate_review'):
        raise HTTPException(409, "Candidate or canonical candidate is already marked as a duplicate.")
    if _overture_candidate_service_class(candidate) != _overture_candidate_service_class(canonical):
        raise HTTPException(409, "The candidates have different service categories.")
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, "A reason is required.")
    decision = {'canonical_candidate_id': canonical.id, 'canonical_gers_id': canonical.gers_id,
                'reason': reason, 'reviewer': reviewer, 'reviewed_at': datetime.now(timezone.utc).isoformat()}
    candidate.assessment = {**(candidate.assessment or {}), 'duplicate_review': decision}
    candidate.status = candidate.outcome = 'exception_review'
    db.add(AuditEvent(entity_type='overture_candidate', entity_id=candidate.id,
                      action='duplicate_candidate_linked', actor=reviewer,
                      detail={**decision, 'duplicate_gers_id': candidate.gers_id}))
    db.commit()
    return {'candidate_id': candidate.id, 'canonical_candidate_id': canonical.id, 'status': 'linked_for_review'}


@router.post("/candidates/{candidate_id}/approve-enrichment", status_code=202)
def approve_overture_candidate_for_enrichment(
    candidate_id: int,
    payload: EnrichmentApprovalPayload,
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Manually release an Overture exception for enrichment only, never publication."""
    candidate = db.query(OvertureCandidate).filter_by(id=candidate_id).with_for_update().one_or_none()
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    if candidate.outcome != "exception_review":
        raise HTTPException(409, "Only candidates in exception review can use this approval action.")
    availability = _enrichment_approval_availability(candidate)
    if settings.new_listing_workflow_enabled and not availability['available']:
        raise HTTPException(409, availability['reason'])
    raw = effective_overture_record(candidate)
    row = _normalised_assessment_row(raw)
    service_class = _overture_candidate_service_class(candidate)
    if service_class not in OVERTURE_IMPORT_SERVICE_TYPES:
        raise HTTPException(409, "This Overture record is outside the supported funeral-sector service classes.")
    website_url = row.get("website")
    if not website_url or _is_non_first_party_url(website_url):
        raise HTTPException(409, "A provider-owned website URL supplied by Overture is required.")

    evidence = dict(candidate.first_party_evidence or {})
    approved_at = datetime.now(timezone.utc).isoformat()
    evidence["enrichment_approval"] = {
        "status": "approved_by_reviewer",
        "approved_by": reviewer,
        "approved_at": approved_at,
        "review_notes": payload.review_notes.strip(),
        "source": "overture_supplied_website_url",
    }
    candidate.first_party_evidence = evidence
    candidate.outcome = "awaiting_enrichment"
    candidate.status = "awaiting_enrichment"
    candidate.last_checked_at = None
    db.add(AuditEvent(
        entity_type="overture_candidate",
        entity_id=candidate.id,
        action="enrichment_exception_approved",
        actor=reviewer,
        detail={"gers_id": candidate.gers_id, "website_url": website_url,
                "review_notes": payload.review_notes.strip(), "approval_scope": "enrichment_only"},
    ))
    db.commit()
    process_overture_candidates.delay(None, 1, candidate.id)
    return {"status": "queued_for_reassessment", "candidate_id": candidate.id,
            "gers_id": candidate.gers_id, "approval_scope": "enrichment_only"}
