"""Screen or transfer drafts from a completed local new-listing run.

Set WAYLANTA_DESTINATION_URL and WAYLANTA_REVIEWER_TOKEN in the environment.
The default is a read-only preview. Publishing requires an explicit council upload or verified Overture export.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID
from urllib.parse import urlsplit, urlunsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def destination_endpoint(base_url: str) -> str:
    parsed = urlsplit(base_url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise ValueError("Destination must be an HTTPS origin without credentials, path, query or fragment")
    return urlunsplit(("https", parsed.netloc, "/api/v1/overture/handoff/preview", "", ""))


def preview_batch(base_url: str, token: str, records: list[dict], *, opener=None) -> dict:
    if not token.strip() or not 1 <= len(records) <= 100 or not all(isinstance(row, dict) for row in records):
        raise ValueError("A reviewer token and between 1 and 100 records are required")
    request = Request(destination_endpoint(base_url),
        data=json.dumps({"records": records}).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    # Reject redirects so reviewer credentials cannot be sent to another host.
    with (opener or build_opener(_RejectRedirects())).open(request, timeout=30) as response:
        body = response.read(1_000_001)
    if len(body) > 1_000_000:
        raise ValueError("Destination response exceeds the size limit")
    result = json.loads(body)
    if not isinstance(result, dict) or not isinstance(result.get("items"), list):
        raise ValueError("Invalid destination response")
    return result


def transfer_draft(base_url: str, token: str, prepared: dict, *, opener=None, publish_council: bool = False, publish_overture: bool = False) -> dict:
    if not token.strip():
        raise ValueError("A reviewer token is required")
    endpoint = destination_endpoint(base_url).replace("/handoff/preview", "/handoff/drafts")
    if publish_council:
        endpoint += "?publish_council=true"
    if publish_overture:
        endpoint += "?publish_overture=true"
    request = Request(endpoint, data=json.dumps(prepared).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with (opener or build_opener(_RejectRedirects())).open(request, timeout=30) as response:
        body = response.read(1_000_001)
    if len(body) > 1_000_000:
        raise ValueError("Destination response exceeds the size limit")
    result = json.loads(body)
    if not isinstance(result, dict) or result.get("status") not in {
        "inserted_draft", "skip_existing_overture_id", "skip_existing_council_venue", "review",
        *(("published",) if publish_council or publish_overture else ()),
        *(("publication_held",) if publish_overture else ()),
    }:
        raise ValueError("Invalid destination response")
    return result


def load_run(run_id: int, *, include_prices: bool, limit: int | None = None, include_laptop_published: bool = False):
    preparation_holds = []
    from app.database import SessionLocal
    from app.models import AuditEvent, OvertureCandidate, OvertureImportRun, PricingEvidence, SourcePermission
    from app.new_listing_handoff import ApprovedCorrectionsTransfer, LaptopPublicationTransfer, PriceTransfer
    from app.overture_corrections import effective_overture_record
    from pydantic import ValidationError
    with SessionLocal() as db:
        run = db.get(OvertureImportRun, run_id)
        if not run or (run.outcomes or {}).get("_meta", {}).get("run_type") != "new_listing_scan":
            raise ValueError("The local run is not a new-listing scan")
        if run.status != "completed":
            raise ValueError("Finish the local run before previewing its listings")
        outcomes = ["enrichment_approved"]
        if include_laptop_published:
            outcomes.append("auto_approved_published")
        publication_audits = set()
        if include_laptop_published and include_prices:
            publication_audits = {
                (event.entity_id, (event.detail or {}).get("gers_id"), (event.detail or {}).get("source_release"))
                for event in (db.query(AuditEvent)
                    .join(OvertureCandidate, OvertureCandidate.id == AuditEvent.entity_id)
                    .filter(AuditEvent.entity_type == "overture_candidate",
                            AuditEvent.action == "auto_approved_published",
                            OvertureCandidate.last_import_run_id == run.id,
                            OvertureCandidate.outcome == "auto_approved_published").yield_per(100))
            }
        candidates = (db.query(OvertureCandidate).filter(
            OvertureCandidate.last_import_run_id == run.id, OvertureCandidate.outcome.in_(outcomes),
        ).order_by(OvertureCandidate.id).yield_per(100))
        records = []
        for candidate in candidates:
            if limit is not None and len(records) >= limit:
                break
            corrections = candidate.approved_corrections or {}
            if corrections and (not corrections.get("fields") or corrections.get("automatic_location")):
                preparation_holds.append({"gers_id": candidate.gers_id, "status": "review",
                                          "reasons": ["automatic_location_corrections_require_destination_review"]})
                continue
            raw = candidate.raw_data or {}
            record = {**raw, "gers_id": candidate.gers_id}
            record.setdefault("name", candidate.candidate_name)
            record.setdefault("postcode", candidate.postcode)
            if include_prices:
                price_rows = []
                if candidate.provider_id and candidate.branch_id:
                    price_rows = (db.query(PricingEvidence)
                        .filter_by(provider_id=candidate.provider_id, branch_id=candidate.branch_id)
                        .filter(PricingEvidence.review_status.in_(["pending", "approved", "auto_approved"])).all())
                fields = PriceTransfer.model_fields.keys() - {"approval", "permission"}
                try:
                    approved = (ApprovedCorrectionsTransfer(revision=corrections.get("revision"),
                                fields=corrections["fields"]).model_dump(mode="json") if corrections else None)
                    gate = (candidate.assessment or {}).get("publication_gate") or {}
                    laptop_publication = None
                    if (candidate.outcome == "auto_approved_published" and gate.get("status") == "published"
                            and not gate.get("reasons")
                            and (candidate.id, candidate.gers_id, candidate.source_release) in publication_audits):
                        publication_run = db.get(OvertureImportRun, gate.get("run_id")) if gate.get("run_id") else None
                        if publication_run and publication_run.status == "completed":
                            laptop_publication = LaptopPublicationTransfer(
                                run_id=publication_run.id, checked_at=gate.get("checked_at"),
                            ).model_dump(mode="json")
                    prices = []
                    for row in price_rows:
                        if (row.evidence_payload or {}).get("superseded_by_price_id"):
                            continue
                        data = {key: getattr(row, key) for key in fields}
                        permission = db.get(SourcePermission, row.source_permission_id) if row.source_permission_id else None
                        if permission and permission.provider_id == candidate.provider_id and permission.permission_status == "approved":
                            data["permission"] = {key: getattr(permission, key) for key in (
                                "source_url", "source_domain", "permission_basis", "permission_reference", "approved_by",
                            )}
                            if row.review_status in {"approved", "auto_approved"} and row.reviewed_by and row.reviewed_at:
                                data["approval"] = {"status": row.review_status, "reviewed_by": row.reviewed_by,
                                                    "reviewed_at": row.reviewed_at, "review_notes": row.review_notes}
                        prices.append(PriceTransfer(**data).model_dump(mode="json", exclude_none=True))
                except ValidationError:
                    preparation_holds.append({"gers_id": candidate.gers_id, "status": "review",
                                              "reasons": ["invalid_local_transfer_evidence"]})
                    continue
                records.append({"record": record, "source_release": candidate.source_release,
                                "first_party_evidence": candidate.first_party_evidence or {}, "prices": prices,
                                **({"approved_corrections": approved} if approved else {}),
                                **({"laptop_publication": laptop_publication} if laptop_publication else {})})
            else:
                record.update(effective_overture_record(candidate))
                records.append({key: record.get(key) for key in
                    ("gers_id", "name", "postcode", "basic_category", "taxonomy_primary", "latitude", "longitude")})
    return records, preparation_holds, run.source_release


def load_council_venues(limit: int | None) -> list[dict]:
    from app.council_venues import COUNCIL_VENUE_SOURCE
    from app.database import SessionLocal
    from app.models import Branch, Provider, SourceObservation

    records = []
    seen = set()
    with SessionLocal() as db:
        observations = (db.query(SourceObservation).join(Branch, Branch.id == SourceObservation.branch_id)
                        .join(Provider, Provider.id == Branch.provider_id)
                        .filter(SourceObservation.source_type == COUNCIL_VENUE_SOURCE,
                                SourceObservation.review_status == "accepted",
                                Branch.status == "published", Provider.status == "published")
                        .order_by(SourceObservation.id.desc()).yield_per(100))
        for observation in observations:
            if observation.branch_id in seen:
                continue
            venue = (observation.observed_data or {}).get("venue")
            if isinstance(venue, dict):
                records.append({"kind": "council_venue", "venue": venue})
                seen.add(observation.branch_id)
                if limit is not None and len(records) >= limit:
                    break
    return records


def transfer_run_history(destination: str, token: str, runs: list[dict]) -> dict:
    endpoint = destination_endpoint(destination).replace("/handoff/preview", "/handoff/run-history")
    request = Request(endpoint, data=json.dumps(runs).encode("utf-8"), method="POST",
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with build_opener(_RejectRedirects()).open(request, timeout=30) as response:
        body = response.read(4097)
    if len(body) > 4096:
        raise ValueError("Run history response exceeds the size limit")
    counts = json.loads(body)
    if (not isinstance(counts, dict) or set(counts) != {"imported", "already_present"}
            or any(type(value) is not int or value < 0 for value in counts.values())
            or sum(counts.values()) != len(runs)):
        raise ValueError("Invalid run history response")
    return counts


def export_jsonl(directory: Path, run_id: int | None, limit: int | None = None, *,
                 history_run_ids=(), source_id=None, history_only=False, include_laptop_published=False, publish_verified_overture=False) -> dict:
    if publish_verified_overture and run_id is None:
        raise ValueError("Verified Overture publication requires a local listing run")
    if bool(history_run_ids) != bool(source_id) or len(history_run_ids) > 100 or (history_only and not history_run_ids):
        raise ValueError("Select up to 100 history runs and provide a stable source UUID")
    history = []
    if history_run_ids:
        from app.handoff_run_history import load_laptop_runs
        history = load_laptop_runs(source_id, history_run_ids)
    if history_only:
        records, holds, release = [], [], None
    elif run_id is None:
        records, holds, release = load_council_venues(limit), [], None
    else:
        workload = {"include_laptop_published": True} if include_laptop_published else {}
        records, holds, release = load_run(run_id, include_prices=True, limit=limit, **workload)
    directory.mkdir()
    digest = hashlib.sha256()
    with (directory / "listings.jsonl").open("xb") as output:
        for record in records:
            line = (json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            output.write(line)
            digest.update(line)
    manifest = {
        "schema_version": 1, "run_id": run_id, "source_release": release,
        "source_kind": "council_venue" if run_id is None else "overture",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "record_count": len(records), "listings_sha256": digest.hexdigest(),
        "preparation_holds": holds,
    }
    if publish_verified_overture:
        manifest["publish_verified_overture"] = True
    if history:
        body = "".join(row.model_dump_json() + "\n" for row in history).encode("utf-8")
        (directory / "run-history.jsonl").write_bytes(body)
        manifest["run_history"] = {"count": len(history), "sha256": hashlib.sha256(body).hexdigest()}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def upload_jsonl(directory: Path, report: Path, destination: str, token: str, *, publish_council: bool = False) -> dict:
    from app.new_listing_handoff import PreparedCouncilVenue, PreparedListing, council_handoff_identity

    destination_endpoint(destination)
    if not token.strip():
        raise ValueError("A reviewer token is required")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise ValueError("Unsupported handoff manifest")
    source = manifest.get("source_kind", "overture")
    if source not in {"overture", "council_venue"}:
        raise ValueError("Unsupported handoff source")
    if publish_council and (source != "council_venue" or not manifest.get("record_count")):
        raise ValueError("Council publication requires a non-empty council venue export")
    publish_overture = manifest.get("publish_verified_overture") is True
    if publish_overture and (source != "overture" or publish_council):
        raise ValueError("Verified Overture publication requires an Overture-only export")
    history = []
    if "run_history" in manifest:
        from app.handoff_run_history import LaptopRun
        meta = manifest["run_history"]
        with (directory / "run-history.jsonl").open("rb") as stream:
            body = stream.read(256_001)
        if (not isinstance(meta, dict) or len(body) > 256_000
                or hashlib.sha256(body).hexdigest() != meta.get("sha256")):
            raise ValueError("Run history does not match the manifest checksum")
        history = [LaptopRun.model_validate_json(line) for line in body.splitlines()]
        if not 1 <= len(history) <= 100 or len(history) != meta.get("count"):
            raise ValueError("Run history does not match the manifest count")
        if len({(row.source_id, row.run_id) for row in history}) != len(history):
            raise ValueError("Repeated run history identity")
    counts = Counter()
    with (directory / "listings.jsonl").open("rb") as listings:
        digest = hashlib.sha256()
        seen = set()
        publication_postcodes = {}
        for line in listings:
            digest.update(line)
            if source == "council_venue":
                prepared = PreparedCouncilVenue.model_validate_json(line)
                identity = council_handoff_identity(prepared.venue)
            else:
                prepared = PreparedListing.model_validate_json(line)
                identity = prepared.record.get("gers_id")
                if publish_overture and prepared.laptop_publication:
                    correction = prepared.approved_corrections
                    postcode = correction.fields.get("postcode").value if correction and "postcode" in correction.fields else prepared.record.get("postcode")
                    publication_postcodes[identity] = " ".join(str(postcode or "").upper().split())
                if prepared.source_release != manifest.get("source_release"):
                    raise ValueError("Export record release differs from the manifest")
            if not isinstance(identity, str) or not identity or identity in seen:
                raise ValueError("Invalid, repeated or inconsistent export identity")
            seen.add(identity)
        if (len(seen) != manifest.get("record_count")
                or digest.hexdigest() != manifest.get("listings_sha256")):
            raise ValueError("Listings do not match the manifest count and checksum")
        postcode_evidence = {}
        if publication_postcodes:
            from app.overture_publication import lookup_postcodes

            keys = list(dict.fromkeys(publication_postcodes.values()))
            for offset in range(0, len(keys), 100):
                postcode_evidence.update(lookup_postcodes(keys[offset:offset + 100], include_diagnostics=True))
            if any(item and item.get("_lookup_error") == "unavailable" for item in postcode_evidence.values()):
                raise RuntimeError("Laptop postcode lookup unavailable; retry before submitting the publication export")
        listings.seek(0)
        with report.open("x", encoding="utf-8", newline="\n") as output:
            for line in listings:
                prepared = json.loads(line)
                if publish_overture:
                    postcode = publication_postcodes.get(prepared["record"]["gers_id"])
                    postal = postcode_evidence.get(postcode)
                    if postal and postal.get("country") and postal.get("latitude") is not None and postal.get("longitude") is not None:
                        prepared["publication_postcode"] = {"postcode": postcode, **{
                            key: postal[key] for key in ("country", "latitude", "longitude")
                        }}
                    result = submit_draft(destination, token, prepared, publish_overture=True)
                elif publish_council:
                    result = submit_draft(destination, token, prepared, publish_council=True)
                else:
                    result = submit_draft(destination, token, prepared)
                output.write(json.dumps(result, ensure_ascii=False) + "\n")
                output.flush()
                counts[result["status"]] += 1
            if history:
                run_counts = transfer_run_history(destination, token, [row.model_dump(mode="json") for row in history])
                output.write(json.dumps({"run_history": run_counts}) + "\n")
    result = {"status": "overture_publication" if publish_overture else "council_publication" if publish_council else "draft_transfer",
              "counts": dict(counts), "report": str(report)}
    if history:
        result["run_history"] = run_counts
    return result


def submit_draft(destination: str, token: str, prepared: dict, *, publish_council: bool = False, publish_overture: bool = False) -> dict:
    try:
        if publish_overture:
            result = transfer_draft(destination, token, prepared, publish_overture=True)
        elif publish_council:
            result = transfer_draft(destination, token, prepared, publish_council=True)
        else:
            result = transfer_draft(destination, token, prepared)
    except HTTPError as exc:
        if exc.code != 422:
            raise
        result = {"status": "review", "reasons": ["destination_validation_failed"]}
    if prepared.get("kind") == "council_venue":
        from app.new_listing_handoff import council_handoff_identity
        return {"council_venue_id": council_handoff_identity(prepared["venue"]), **result}
    return {"gers_id": prepared["record"]["gers_id"], **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--batch", help="JSON file containing a list of up to 100 prepared records")
    source.add_argument("--run-id", type=int, help="Completed local new-listing run")
    source.add_argument("--council-venues", action="store_true", help="Export the latest accepted council source per published local venue")
    source.add_argument("--run-history-only", action="store_true", help="Export historical runs without listing drafts")
    source.add_argument("--upload-jsonl", type=Path, help="Upload a JSONL export directory as drafts")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--transfer", action="store_true", help="Insert eligible drafts directly from a local run")
    mode.add_argument("--export-jsonl", type=Path, help="Export a local run into a new directory")
    parser.add_argument("--limit", type=int, help="Maximum number of records to export")
    parser.add_argument("--report", type=Path, help="New JSONL report file for this upload attempt")
    parser.add_argument("--history-run-id", type=int, action="append", default=[], help="Completed laptop run ID to include; repeat for several runs")
    parser.add_argument("--history-source-id", type=UUID, help="Stable UUID identifying the laptop database")
    parser.add_argument("--publish-council", action="store_true", help="Publish verified council venues that pass destination checks")
    parser.add_argument("--include-laptop-published", action="store_true", help="Include locally published Overture records in a draft export")
    parser.add_argument("--publish-verified-overture", action="store_true", help="Mark an Overture export for one-step publication of laptop-verified listings")
    args = parser.parse_args()
    if args.publish_verified_overture and (args.run_id is None or not args.export_jsonl):
        parser.error("--publish-verified-overture requires --run-id and --export-jsonl")
    if args.publish_council and not args.upload_jsonl:
        parser.error("--publish-council requires --upload-jsonl")
    if args.include_laptop_published and (not args.export_jsonl or args.run_id is None):
        parser.error("--include-laptop-published requires --run-id and --export-jsonl")
    if (args.history_run_id or args.history_source_id or args.run_history_only) and not args.export_jsonl:
        parser.error("Run history options require --export-jsonl")
    if args.transfer and args.run_id is None:
        parser.error("Direct transfer requires --run-id")
    if args.export_jsonl and args.run_id is None and not args.council_venues and not args.run_history_only:
        parser.error("Export requires --run-id, --council-venues or --run-history-only")
    if args.council_venues and not args.export_jsonl:
        parser.error("--council-venues requires --export-jsonl")
    if args.limit is not None and (not args.export_jsonl or args.limit < 1):
        parser.error("--limit requires a positive number and --export-jsonl")
    if bool(args.report) != bool(args.upload_jsonl):
        parser.error("--upload-jsonl and --report must be used together")
    if args.export_jsonl:
        print(json.dumps(export_jsonl(args.export_jsonl, args.run_id, args.limit,
                                     history_run_ids=args.history_run_id, source_id=args.history_source_id,
                                     history_only=args.run_history_only, include_laptop_published=args.include_laptop_published or args.publish_verified_overture,
                                     publish_verified_overture=args.publish_verified_overture), indent=2))
        return
    destination = os.environ.get("WAYLANTA_DESTINATION_URL", "")
    token = os.environ.get("WAYLANTA_REVIEWER_TOKEN", "")
    if args.upload_jsonl:
        print(json.dumps(upload_jsonl(args.upload_jsonl, args.report, destination, token, publish_council=args.publish_council), indent=2))
        return
    if args.batch:
        records = json.loads(Path(args.batch).read_text(encoding="utf-8"))
        preparation_holds = []
    else:
        records, preparation_holds, _ = load_run(args.run_id, include_prices=args.transfer)
    if not isinstance(records, list):
        raise ValueError("The input must be a list of records")
    results = preparation_holds
    if args.transfer:
        results.extend(submit_draft(destination, token, prepared) for prepared in records)
    else:
        for offset in range(0, len(records), 100):
            result = preview_batch(destination, token, records[offset:offset + 100])
            results.extend(result["items"])
    print(json.dumps({"status": "draft_transfer" if args.transfer else "preview_only", "items": results}, indent=2))


if __name__ == "__main__":
    main()
