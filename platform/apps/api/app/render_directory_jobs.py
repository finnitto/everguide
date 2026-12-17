"""Explicit Render jobs. The module runs in temporary job compute, never in the web process."""
import json
import re
import sys
from typing import Literal
from collections import Counter
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import exists, text

from app.config import settings
from app.database import SessionLocal
from app.models import OvertureCandidate, OvertureImportRun, PricingEvidence


class RenderJobInput(BaseModel):
    job: Literal["import", "councils", "assessment", "publication", "prices", "pipeline"]
    scope: Literal["small", "england"] = "small"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def render_jobs_available():
    return (bool(settings.render_jobs_api_key.get_secret_value()) and
            bool(re.fullmatch(r"srv-[a-z0-9]+", settings.render_jobs_service_id)))


def _render_request(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(f"https://api.render.com/v1/services/{settings.render_jobs_service_id}/jobs{path}",
        data=data, headers={"Authorization": f"Bearer {settings.render_jobs_api_key.get_secret_value()}",
                           "Content-Type": "application/json"})
    with build_opener(_NoRedirect()).open(request, timeout=6) as response:
        return json.load(response)


def reconcile_render_jobs(db):
    """Reflect failures that occurred before the application runner could update the run."""
    if not render_jobs_available():
        return
    active = db.query(OvertureImportRun).filter(OvertureImportRun.status.in_(["queued", "running"]),
        OvertureImportRun.outcomes["_meta"]["run_type"].as_string() == "render_job").all()
    for run in active:
        job_id = run.outcomes["_meta"].get("render_job_id", "")
        if not re.fullmatch(r"job-[a-z0-9]+", job_id):
            continue
        try:
            status = _render_request("/" + job_id).get("status")
        except (OSError, ValueError):
            continue
        if status in {"failed", "canceled", "cancelled", "succeeded"}:
            db.refresh(run)
            if run.status in {"queued", "running"}:
                run.status = "failed"
                run.error_message = f"Render job ended ({status}) before the directory run completed."
                run.completed_at = datetime.now(timezone.utc)
                db.commit()


def _create_render_run(db, payload, reviewer):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512033)"))
    if db.query(OvertureImportRun.id).filter(OvertureImportRun.status.in_(["queued", "running", "processing", "price_enrichment"]),
            OvertureImportRun.outcomes["_meta"]["run_type"].as_string() == "render_job").first():
        raise HTTPException(409, "A Render directory job is already active.")
    run = OvertureImportRun(status="queued", outcomes={"_meta": {
        "run_type": "render_job", "ingestion_method": "render_on_demand", "job_kind": payload.job,
        "scope": payload.scope, "requested_by": reviewer,
    }})
    db.add(run)
    db.commit()
    return run


def start_render_job(db, payload, reviewer):
    if not render_jobs_available():
        raise HTTPException(409, "On-demand Render jobs are not configured in this environment.")
    reconcile_render_jobs(db)
    run = _create_render_run(db, payload, reviewer)
    try:
        job = _render_request("", {"startCommand": f"python -m app.render_directory_jobs {run.id}",
                                   "planId": "plan-srv-010" if payload.scope == "england" or payload.job in {"import", "councils", "pipeline"} else "plan-srv-008"})
        job_id = job.get("id", "") if isinstance(job, dict) else ""
        if not re.fullmatch(r"job-[a-z0-9]+", job_id):
            raise ValueError("Invalid Render job response")
    except (HTTPError, URLError, OSError, ValueError) as exc:
        db.refresh(run)
        if run.status == "queued":
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = "Render did not confirm that the job was started."
            db.commit()
        raise HTTPException(502, "Render did not confirm that the job was started.") from exc
    db.refresh(run)
    run.outcomes = {**run.outcomes, "_meta": {**run.outcomes["_meta"], "render_job_id": job_id}}
    db.commit()
    return {"run_id": run.id, "status": run.status, "render_job_id": job_id}


def _run_step(job, scope, run_id):
    from app.overture_feed import poll_latest_overture_release
    from app.council_venue_tasks import publish_council_sources
    from app.overture_tasks import process_overture_candidates, publish_overture_drafts, _core_overture_candidate
    from app.pricing_enrichment import queue_overture_candidate_for_pricing, enrich_overture_candidate_prices
    from app.config import settings

    settings.new_listing_workflow_enabled = True
    small = scope == "small"
    task_id = f"render-job-{run_id}-{job}"
    if job == "import":
        settings.overture_feed_enabled = True
        settings.overture_auto_process = False
        result = poll_latest_overture_release.apply(kwargs={"pilot": small, "record_limit": 5 if small else None},
                                                    task_id=task_id).get()
        with SessionLocal() as db:
            child = db.get(OvertureImportRun, result["run_id"]) if result.get("run_id") else None
            return {"checked": result.get("records_discovered", 0), "outcomes": {
                "imported": int(child.records_imported or 0) if child else 0,
            }}
    if job == "councils":
        settings.new_listing_workflow_enabled = settings.council_venue_auto_publish = True
        result = publish_council_sources.apply(kwargs={"authority_limit": 1 if small else None}, task_id=task_id).get()
        if result.get("status") != "completed":
            raise RuntimeError("Council discovery failed.")
        return {"checked": len(result.get("authorities", {})) + len(result.get("venues", {})),
                "outcomes": {key: result.get(key, 0) for key in ("published", "held", "already_published")}}

    settings.overture_auto_publish = False
    settings.price_enrichment_enabled = job == "prices"
    with SessionLocal() as db:
        query = db.query(OvertureCandidate).order_by(OvertureCandidate.id)
        if job == "assessment":
            query = query.filter(OvertureCandidate.outcome == "awaiting_enrichment")
        elif job == "publication":
            query = query.filter(OvertureCandidate.outcome == "enrichment_approved")
        else:
            query = query.filter(OvertureCandidate.provider_id.is_not(None), OvertureCandidate.branch_id.is_not(None))
            if small:
                query = query.filter(~exists().where(PricingEvidence.branch_id == OvertureCandidate.branch_id,
                    PricingEvidence.review_status.in_(["approved", "auto_approved"])))
        ids = []
        for candidate in query.yield_per(100):
            if not _core_overture_candidate(candidate):
                continue
            if job == "prices":
                if not queue_overture_candidate_for_pricing(db, candidate, trigger="render_on_demand",
                        requested_by="render-job", run_id=run_id):
                    continue
            ids.append(candidate.id)
            if small and len(ids) == 5:
                break
        db.commit()

    if job == "publication":
        if not ids:
            return {"checked": 0, "outcomes": {"published": 0, "held": 0}}
        settings.overture_auto_publish = True
        with SessionLocal() as db:
            child = OvertureImportRun(status="queued", records_received=len(ids), records_processed=0,
                outcomes={"_meta": {"run_type": "publication", "ingestion_method": "automatic_publication",
                                     "candidate_ids": ids, "execution": "Render", "parent_run_id": run_id}})
            db.add(child)
            db.commit()
            child_id = child.id
        publish_overture_drafts.run(child_id)
        with SessionLocal() as db:
            child = db.get(OvertureImportRun, child_id)
            return {"checked": child.records_processed, "outcomes": {k: v for k, v in child.outcomes.items() if k != "_meta"}}

    outcomes = Counter()
    for count, candidate_id in enumerate(ids, start=1):
        if job == "assessment":
            process_overture_candidates.run(limit=1, candidate_id=candidate_id)
            with SessionLocal() as db:
                candidate = db.get(OvertureCandidate, candidate_id)
                outcomes[candidate.outcome if candidate else "missing"] += 1
        else:
            result = enrich_overture_candidate_prices.run(candidate_id)
            outcomes[result["status"]] += 1
        with SessionLocal() as db:
            run = db.get(OvertureImportRun, run_id)
            meta = run.outcomes["_meta"]
            run.records_processed = meta.get("prior_checked", 0) + count
            run.records_received = meta.get("prior_checked", 0) + len(ids)
            run.outcomes = {**run.outcomes, "current_outcomes": dict(outcomes)}
            db.commit()
    return {"checked": len(ids), "outcomes": dict(outcomes)}


def run_from_render(run_id):
    # Only the command generated from an explicit database request reaches here.
    with SessionLocal() as db:
        run = db.query(OvertureImportRun).filter_by(id=run_id).with_for_update().one()
        meta = run.outcomes["_meta"]
        if run.status != "queued" or meta.get("run_type") != "render_job":
            raise RuntimeError("Render job does not match a queued directory request.")
        job, scope = meta["job_kind"], meta["scope"]
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        db.commit()
    steps = ("import", "councils", "assessment", "publication", "prices") if job == "pipeline" else (job,)
    results = {}
    try:
        for step in steps:
            with SessionLocal() as db:
                run = db.get(OvertureImportRun, run_id)
                run.outcomes = {**run.outcomes, "_meta": {**run.outcomes["_meta"], "phase": step,
                    "prior_checked": sum(x["checked"] for x in results.values())}}
                db.commit()
            results[step] = _run_step(step, scope, run_id)
        with SessionLocal() as db:
            run = db.get(OvertureImportRun, run_id)
            run.records_processed = run.records_received = sum(r["checked"] for r in results.values())
            run.outcomes = {"_meta": {**run.outcomes["_meta"], "phase": "complete"}, "steps": results}
            run.status = "completed"
            run.completed_at = datetime.now(timezone.utc)
            db.commit()
    except Exception:
        with SessionLocal() as db:
            run = db.get(OvertureImportRun, run_id)
            run.status = "failed"
            run.error_message = "A Render directory step failed. See the Render job logs."
            run.completed_at = datetime.now(timezone.utc)
            run.outcomes = {**run.outcomes, "steps": results}
            db.commit()
        raise


if __name__ == "__main__":
    if sys.argv[1:] == ["--small-prices"]:
        with SessionLocal() as db:
            run_id = _create_render_run(db, RenderJobInput(job="prices"), "operator:render-smoke").id
        run_from_render(run_id)
    else:
        run_from_render(int(sys.argv[1]))
