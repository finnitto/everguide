from datetime import datetime, timezone
import re
from collections import Counter
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, distinct, text, or_, String, cast
from sqlalchemy.orm import Session
from app.database import get_db
from app.config import settings
from app.models import OvertureCandidate, OvertureImportRun, Provider, Branch, AuditEvent
from app.overture_approval import assess_overture_candidate
from app.overture_publication import lookup_postcodes, postcode_location_reason, publication_retry_due
from app.pricing_enrichment import (
    PRICE_PARSER_VERSION,
    queue_approved_overture_candidates_for_pricing,
    queue_overture_candidate_for_pricing,
    dispatch_queued_price_enrichment,
)
from app.overture_tasks import (
    process_overture_candidates, _is_non_first_party_url, _normalised_assessment_row,
    _overture_website_urls,
    _overture_identity_collision_flags, _existing_provider_match,
    publish_overture_drafts, _uses_related_classification, _core_overture_candidate,
)
from app.candidate_quality import OVERTURE_IMPORT_SERVICE_TYPES, classify_service, normalise_identity_name
from app.overture_feed import poll_latest_overture_release
from app.identity_review_auth import require_identity_reviewer
from app.service_categories import pilot_category_name_supported, OVERTURE_RELATED_TAXONOMIES

router = APIRouter(prefix="/api/v1/overture", tags=["Overture discovery and approval"], dependencies=[Depends(require_identity_reviewer)])
OVERTURE_ENRICHMENT_BATCH_SIZE = 20
OVERTURE_ENRICHMENT_FANOUT = 8

class OvertureImportPayload(BaseModel):
    records: list[dict] = Field(min_length=1, max_length=5000)
    source_release: str | None = Field(default=None, max_length=80)


class EnrichmentApprovalPayload(BaseModel):
    review_notes: str = Field(min_length=3, max_length=1000)


class FailedPriceRetryPayload(BaseModel):
    source_run_id: int = Field(gt=0)
    recheck_no_price_sample: bool = False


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
    return {"items": sorted(groups.values(), key=lambda group: group["category"]),
            "related_feed_enabled": settings.overture_related_services_enabled,
            "note": "Counts reflect stored candidate assessments and may differ from live provider or branch publication status."}


@router.get("/publication/preview")
def preview_publication(after_id: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """Preview linked drafts without changing candidates or provider records."""
    if not 1 <= limit <= 100 or after_id < 0:
        raise HTTPException(400, "limit must be 1–100 and after_id must be non-negative")
    candidates = (db.query(OvertureCandidate)
        .filter(OvertureCandidate.id > after_id, OvertureCandidate.outcome.in_(["enrichment_approved", "exception_review"]))
        .order_by(OvertureCandidate.id).limit(limit).all())
    postcodes = lookup_postcodes([c.postcode for c in candidates])
    items = [_publication_decision(db, candidate, postcodes) for candidate in candidates]
    return {"items": items, "checked": len(items),
            "eligible": sum(1 for item in items if item["eligible"]),
            "next_after_id": candidates[-1].id if len(candidates) == limit else None}


def _publication_decision(db, candidate, postcodes):
    """Use the same eligibility rules for previews and publication writes."""
    return _publication_decisions(db, [candidate], postcodes)[0]


def _publication_decisions(db, candidates, postcodes):
    items = []
    for candidate in candidates:
        raw = dict(candidate.raw_data or {})
        import_run = db.get(OvertureImportRun, candidate.last_import_run_id) if candidate.last_import_run_id else None
        related_pilot = bool(import_run and ((import_run.outcomes or {}).get("_meta") or {}).get("ingestion_method") == "thurrock_related_pilot")
        row = _normalised_assessment_row(raw)
        evidence = dict(candidate.first_party_evidence or {})
        scope = str(raw.get("geography_scope") or "thurrock").lower()
        point = evidence.get("point_in_scope")
        duplicate, coordinate_conflict = _overture_identity_collision_flags(db, candidate)
        existing_conflict, parent = _existing_provider_match(db, row, candidate=candidate)
        assessment = assess_overture_candidate(
            row, first_party_evidence=evidence,
            point_in_england=point if scope == "england" else None,
            point_in_thurrock=point if scope != "england" else None,
            geography_scope=scope, duplicate_conflict=duplicate,
            include_related=settings.overture_related_services_enabled or related_pilot,
            location_conflict=coordinate_conflict, existing_provider_conflict=existing_conflict,
        )
        reasons = [r for r in assessment.get("reasons", "").split(";") if r]
        if (candidate.assessment or {}).get("duplicate_review"):
            reasons.append("reviewed_duplicate_or_location_conflict")
        if not _core_overture_candidate(candidate):
            reasons.append("registration_only_service")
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
        website_only_exception = (candidate.outcome == "exception_review" and
            set(filter(None, str((candidate.assessment or {}).get("reasons") or "").split(";"))) == {"overture_first_party_website_unavailable"})
        if (candidate.status != candidate.outcome or
                not (candidate.outcome == "enrichment_approved" or website_only_exception)):
            reasons.append("candidate_no_longer_eligible_for_publication")
        postcode_key = " ".join(str(candidate.postcode or "").upper().split())
        location_reason = postcode_location_reason(raw, postcodes.get(postcode_key))
        if location_reason:
            reasons.append(location_reason)
        if "".join(str(raw.get("postcode") or "").upper().split()) != "".join(str(candidate.postcode or "").upper().split()):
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
        if provider and provider.provider_type != OVERTURE_IMPORT_SERVICE_TYPES.get(assessment.get("service_class")):
            reasons.append("provider_service_class_mismatch")
        items.append({"candidate_id": candidate.id, "name": candidate.candidate_name,
                      "postcode": candidate.postcode, "eligible": not reasons,
                      "reasons": list(dict.fromkeys(reasons))})
    return items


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
        OvertureCandidate.outcome == "enrichment_approved",
        OvertureCandidate.status == OvertureCandidate.outcome).order_by(OvertureCandidate.id).all()
    ids = [c.id for c in candidates if _core_overture_candidate(c) and (retry_held or publication_retry_due(c))]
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


@router.get("/status", dependencies=[Depends(require_identity_reviewer)])
def overture_status(db: Session = Depends(get_db)):
    counts = dict(db.query(OvertureCandidate.outcome, func.count(OvertureCandidate.id)).group_by(OvertureCandidate.outcome).all())
    latest = db.query(OvertureImportRun).order_by(OvertureImportRun.id.desc()).first()
    last_check = db.query(AuditEvent).filter(AuditEvent.entity_type == "overture_feed").order_by(AuditEvent.id.desc()).first()
    return {"pipeline_enabled": True, "automatic_processing": settings.overture_auto_process,
        "automatic_enrichment_enabled": settings.overture_auto_process and settings.price_enrichment_enabled,
        "price_enrichment_enabled": settings.price_enrichment_enabled,
        "feed_enabled": settings.overture_feed_enabled,
        "scheduled_tasks_enabled": settings.overture_scheduled_tasks_enabled,
        "feed_schedule_enabled": settings.overture_feed_enabled and settings.overture_scheduled_tasks_enabled,
        "feed_schedule": f"Daily at {settings.overture_feed_daily_hour:02d}:{settings.overture_feed_daily_minute:02d} Europe/London",
        "last_feed_check": {"action": last_check.action, "detail": last_check.detail, "created_at": last_check.created_at} if last_check else None,
        "automatic_publication_enabled": settings.overture_auto_publish,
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
        if not _core_overture_candidate(candidate):
            continue
        if candidate.outcome == "awaiting_enrichment":
            selected.append(candidate)
            continue
        if not _overture_website_urls(dict(candidate.raw_data or {})):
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
def list_overture_imports(limit: int = 20, db: Session = Depends(get_db)):
    rows = db.query(OvertureImportRun).order_by(OvertureImportRun.id.desc()).limit(min(max(limit, 1), 100)).all()
    return {"items": [_run_dict(row, db) for row in rows]}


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
    if source_meta.get("run_type") not in {"enrichment_retry", "price_retry"} or not source_ids:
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


@router.get("/candidates", dependencies=[Depends(require_identity_reviewer)])
def list_overture_candidates(outcome: str | None = None, limit: int = 100, offset: int = 0,
                             queue: str | None = None, q: str | None = None, db: Session = Depends(get_db)):
    query = db.query(OvertureCandidate)
    if queue not in (None, "review", "publication_held"):
        raise HTTPException(400, "Unknown candidate queue")
    publication_held = OvertureCandidate.assessment["publication_gate"]["status"].as_string() == "held"
    if queue == "publication_held":
        query = query.filter(publication_held)
    elif queue == "review":
        query = query.filter(or_(OvertureCandidate.outcome.in_(["exception_review", "awaiting_enrichment"]), publication_held))
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(or_(OvertureCandidate.candidate_name.ilike(term), OvertureCandidate.postcode.ilike(term),
                                 OvertureCandidate.gers_id.ilike(term), cast(OvertureCandidate.assessment, String).ilike(term)))
    if outcome:
        query = query.filter(OvertureCandidate.outcome == outcome)
    total = query.count()
    rows = query.order_by(OvertureCandidate.candidate_name.asc()).offset(max(0, offset)).limit(min(max(1, limit), 500)).all()
    return {"count": total, "items": [{"id": row.id, "gers_id": row.gers_id,
        "candidate_name": row.candidate_name, "postcode": row.postcode,
        "status": row.status, "outcome": row.outcome, "assessment": row.assessment,
        "overture_website_url": _normalised_assessment_row(dict(row.raw_data or {})).get("website"),
        "first_party_evidence": row.first_party_evidence,
        "pricing_enrichment": (row.first_party_evidence or {}).get("pricing_enrichment", {"status": "not_requested"}),
        "provider_id": row.provider_id,
        "branch_id": row.branch_id, "last_checked_at": row.last_checked_at} for row in rows]}


@router.post("/candidates/{candidate_id}/approve-enrichment", status_code=202)
def approve_overture_candidate_for_enrichment(
    candidate_id: int,
    payload: EnrichmentApprovalPayload,
    reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Manually release an Overture exception for enrichment only, never publication."""
    candidate = db.get(OvertureCandidate, candidate_id)
    if candidate is None:
        raise HTTPException(404, "Overture candidate not found.")
    if candidate.outcome != "exception_review":
        raise HTTPException(409, "Only candidates in exception review can use this approval action.")
    raw = dict(candidate.raw_data or {})
    row = _normalised_assessment_row(raw)
    service_class = classify_service(
        name=row.get("name") or candidate.candidate_name,
        basic_category=row.get("basic_category"),
        taxonomy_primary=row.get("taxonomy_primary"),
        website="",
        description=row.get("description", ""),
        include_related=_uses_related_classification(candidate),
    )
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
