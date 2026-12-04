"""Bounded Overture related-service pilot. Never refresh existing GERS IDs.

Run prepare first, inspect the JSON, then apply it. Both steps independently
verify release, taxonomy, coordinates and the ONS Thurrock boundary.
"""
import argparse
import json
import re
from pathlib import Path
from app.config import settings
from app.database import SessionLocal
from app.models import OvertureCandidate, OvertureImportRun
from app.overture_feed import PLACES_S3_TEMPLATE, _normalise_record
from app.overture_tasks import _get_ons_boundary, _inside_boundary, import_overture_records, process_overture_candidates
from app.service_categories import OVERTURE_RELATED_TAXONOMIES

BOUNDS = (0.20, 51.42, 0.57, 51.59)


def valid_record(record, boundary):
    lon, lat = record.get("longitude"), record.get("latitude")
    return (record.get("taxonomy_primary") in OVERTURE_RELATED_TAXONOMIES and
            isinstance(lon, (float, int)) and isinstance(lat, (float, int)) and
            BOUNDS[0] <= lon <= BOUNDS[2] and BOUNDS[1] <= lat <= BOUNDS[3] and
            _inside_boundary(boundary, lon, lat) is True and bool(record.get("gers_id")) and bool(record.get("name")))


def prepare(release, path):
    import duckdb
    boundary = _get_ons_boundary("thurrock")
    db = SessionLocal()
    try:
        known = {row[0] for row in db.query(OvertureCandidate.gers_id).all()}
    finally:
        db.close()
    con = duckdb.connect(":memory:")
    try:
        con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2'; SET enable_progress_bar=false")
        rows = con.execute("""SELECT id, names.primary, CAST(basic_category AS VARCHAR), taxonomy.primary,
            CAST(confidence AS VARCHAR), to_json(addresses), to_json(phones), to_json(websites), to_json(sources),
            ST_X(geometry), ST_Y(geometry) FROM read_parquet(?, hive_partitioning=true)
            WHERE bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ?
            AND taxonomy.primary IN (""" + ",".join("?" for _ in OVERTURE_RELATED_TAXONOMIES) + ")",
            [PLACES_S3_TEMPLATE.format(release=release), BOUNDS[2], BOUNDS[0], BOUNDS[3], BOUNDS[1], *OVERTURE_RELATED_TAXONOMIES]).fetchall()
    finally:
        con.close()
    records = []
    skipped_existing = 0
    seen = set()
    for row in rows:
        record = _normalise_record(row)
        if not record or not valid_record(record, boundary) or record["gers_id"] in seen:
            continue
        seen.add(record["gers_id"])
        if record["gers_id"] in known:
            skipped_existing += 1
            continue
        record["geography_scope"] = "thurrock"
        records.append(record)
    Path(path).write_text(json.dumps({"release": release, "bounds": BOUNDS, "scope": "thurrock_related_pilot", "skipped_existing": skipped_existing, "records": records}, indent=2), encoding="utf8")
    print(json.dumps({"prepared": len(records), "skipped_existing": skipped_existing, "path": path}))


def apply(path):
    payload = json.loads(Path(path).read_text(encoding="utf8"))
    release, records = payload.get("release", ""), payload.get("records")
    if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", release) or payload.get("scope") != "thurrock_related_pilot"
            or payload.get("bounds") != list(BOUNDS) or not isinstance(records, list) or len(records) > 500):
        raise ValueError("Invalid bounded pilot manifest")
    boundary = _get_ons_boundary("thurrock")
    ids = [record.get("gers_id") for record in records]
    if len(ids) != len(set(ids)) or any(not valid_record(record, boundary) or record.get("geography_scope") != "thurrock" for record in records):
        raise ValueError("Pilot contains invalid, duplicate or out-of-area records")
    db = SessionLocal()
    try:
        existing = {row[0] for row in db.query(OvertureCandidate.gers_id).filter(OvertureCandidate.gers_id.in_(ids)).all()} if ids else set()
        records = [record for record in records if record["gers_id"] not in existing]
        if not records:
            print(json.dumps({"status": "nothing_to_import", "skipped_existing": len(existing)}))
            return
        run = OvertureImportRun(status="queued", source_release=release, outcomes={"_meta": {"ingestion_method": "thurrock_related_pilot", "geography_scope": "thurrock", "bounds": BOUNDS}})
        db.add(run); db.commit(); run_id = run.id
    finally:
        db.close()
    # These settings are process-local, not persisted or enabled for workers.
    settings.overture_related_services_enabled = True
    settings.overture_auto_process = False
    result = import_overture_records.run(run_id, records, release, finalize=True)
    print(json.dumps({"import": result, "skipped_existing": len(existing)}), flush=True)
    while True:
        result = process_overture_candidates.run(run_id, 20)
        print(json.dumps({"processing": result}), flush=True)
        if not result.get("records_processed"):
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "apply"))
    parser.add_argument("--release", default="2026-11-18.0")
    parser.add_argument("--file", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", args.release):
        parser.error("Invalid release")
    if args.action == "prepare": prepare(args.release, args.file)
    else: apply(args.file)


if __name__ == "__main__": main()
