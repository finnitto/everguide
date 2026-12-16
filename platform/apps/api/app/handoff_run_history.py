"""Portable summaries of completed laptop runs."""
from datetime import timezone
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from app.models import AuditEvent, OvertureImportRun

RUN_HISTORY_ACTION = "laptop_run_history_imported"


class LaptopRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: UUID
    run_id: int = Field(gt=0)
    ingestion_method: str = Field(min_length=1, max_length=80)
    run_type: str | None = Field(default=None, max_length=80)
    started_at: AwareDatetime
    completed_at: AwareDatetime
    checked: int = Field(ge=0)
    total: int = Field(ge=0)
    published: int | None = Field(default=None, ge=0)
    held: int | None = Field(default=None, ge=0)
    prices_queued: int = Field(default=0, ge=0)
    prices_terminal: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def normalize_times(self):
        self.started_at = self.started_at.astimezone(timezone.utc)
        self.completed_at = self.completed_at.astimezone(timezone.utc)
        if self.completed_at < self.started_at:
            raise ValueError("Run finish precedes start")
        return self

    def history_item(self, audit_id):
        return {
            "id": audit_id, "laptop_run_id": self.run_id, "status": "completed",
            "ingestion_method": self.ingestion_method,
            "started_at": self.started_at, "completed_at": self.completed_at,
            "records_processed": self.checked, "records_received": self.total,
            "outcomes": {"published": self.published, "held": self.held, "_meta": {"run_type": self.run_type}},
            "progress": {"prices_terminal": self.prices_terminal, "prices_queued": self.prices_queued},
        }


def load_laptop_runs(source_id, run_ids):
    from app.database import SessionLocal

    with SessionLocal() as db:
        runs = []
        for run_id in dict.fromkeys(run_ids):
            run = db.get(OvertureImportRun, run_id)
            if not run or run.status != "completed" or not run.started_at or not run.completed_at:
                raise ValueError(f"Laptop run {run_id} must be completed with both timestamps")
            outcomes = run.outcomes or {}
            meta = outcomes.get("_meta") or {}
            runs.append(LaptopRun(
                source_id=source_id, run_id=run.id, started_at=run.started_at, completed_at=run.completed_at,
                ingestion_method=meta.get("ingestion_method", "manual_csv"), run_type=meta.get("run_type"),
                checked=run.records_processed, total=meta.get("target_count") or run.records_received,
                published=outcomes.get("published"), held=outcomes.get("held"),
                prices_queued=meta.get("pricing_enrichment_queued") or 0,
                prices_terminal=meta.get("pricing_enrichment_terminal") or 0,
            ))
        return runs


def import_laptop_runs(db, runs, reviewer):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512032)"))
    counts = {"imported": 0, "already_present": 0}
    for run in runs:
        payload = run.model_dump(mode="json")
        existing = (db.query(AuditEvent.detail).filter_by(action=RUN_HISTORY_ACTION, entity_id=run.run_id)
                    .filter(AuditEvent.detail["source_id"].as_string() == str(run.source_id)).one_or_none())
        if existing:
            if existing.detail != payload:
                raise ValueError(f"Laptop run {run.run_id} conflicts with a previously imported snapshot")
            counts["already_present"] += 1
        else:
            db.add(AuditEvent(entity_type="laptop_run", entity_id=run.run_id, action=RUN_HISTORY_ACTION,
                              actor=reviewer, detail=payload))
            db.flush()
            counts["imported"] += 1
    return counts
