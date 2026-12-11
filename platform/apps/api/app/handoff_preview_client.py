"""Screen or transfer drafts from a completed local new-listing run.

Set WAYLANTA_DESTINATION_URL and WAYLANTA_REVIEWER_TOKEN in the environment.
The default is a read-only preview. --transfer inserts drafts, never publishes.
"""
import argparse
import json
import os
from pathlib import Path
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


def transfer_draft(base_url: str, token: str, prepared: dict, *, opener=None) -> dict:
    if not token.strip():
        raise ValueError("A reviewer token is required")
    endpoint = destination_endpoint(base_url).replace("/handoff/preview", "/handoff/drafts")
    request = Request(endpoint, data=json.dumps(prepared).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with (opener or build_opener(_RejectRedirects())).open(request, timeout=30) as response:
        body = response.read(1_000_001)
    if len(body) > 1_000_000:
        raise ValueError("Destination response exceeds the size limit")
    result = json.loads(body)
    if not isinstance(result, dict) or result.get("status") not in {"inserted_draft", "skip_existing_overture_id", "review"}:
        raise ValueError("Invalid destination response")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--batch", help="JSON file containing a list of up to 100 prepared records")
    source.add_argument("--run-id", type=int, help="Local new-listing run to preview in batches")
    parser.add_argument("--transfer", action="store_true", help="Insert eligible drafts into the configured destination")
    args = parser.parse_args()
    preparation_holds = []
    if args.transfer and args.batch:
        raise ValueError("Draft transfer requires a completed local run; arbitrary batches cannot be transferred")
    if args.batch:
        records = json.loads(Path(args.batch).read_text(encoding="utf-8"))
    else:
        from app.database import SessionLocal
        from app.models import OvertureCandidate, OvertureImportRun, PricingEvidence
        from app.new_listing_handoff import PriceTransfer
        from pydantic import ValidationError
        with SessionLocal() as db:
            run = db.get(OvertureImportRun, args.run_id)
            if not run or (run.outcomes or {}).get("_meta", {}).get("run_type") != "new_listing_scan":
                raise ValueError("The local run is not a new-listing scan")
            if run.status != "completed":
                raise ValueError("Finish the local run before previewing its listings")
            candidates = (db.query(OvertureCandidate).filter_by(last_import_run_id=run.id,
                          outcome="enrichment_approved").order_by(OvertureCandidate.id).all())
            records = []
            for candidate in candidates:
                if candidate.approved_corrections:
                    preparation_holds.append({"gers_id": candidate.gers_id, "status": "review",
                                              "reasons": ["reviewer_corrections_require_destination_review"]})
                    continue
                raw = candidate.raw_data or {}
                record = {**raw, "gers_id": candidate.gers_id, "name": candidate.candidate_name,
                          "postcode": candidate.postcode}
                if args.transfer:
                    price_rows = (db.query(PricingEvidence)
                        .filter_by(provider_id=candidate.provider_id, branch_id=candidate.branch_id)
                        .filter(PricingEvidence.review_status.in_(["pending", "approved"])).all())
                    fields = PriceTransfer.model_fields
                    try:
                        prices = [PriceTransfer(**{key: getattr(row, key) for key in fields}).model_dump(mode="json")
                                  for row in price_rows]
                    except ValidationError:
                        preparation_holds.append({"gers_id": candidate.gers_id, "status": "review",
                                                  "reasons": ["invalid_local_price_evidence"]})
                        continue
                    records.append({"record": record, "source_release": candidate.source_release,
                                    "first_party_evidence": candidate.first_party_evidence or {}, "prices": prices})
                else:
                    records.append({key: record.get(key) for key in
                        ("gers_id", "name", "postcode", "basic_category", "taxonomy_primary", "latitude", "longitude")})
    if not isinstance(records, list):
        raise ValueError("The input must be a list of records")
    results = preparation_holds
    destination = os.environ.get("WAYLANTA_DESTINATION_URL", "")
    token = os.environ.get("WAYLANTA_REVIEWER_TOKEN", "")
    if args.transfer:
        for prepared in records:
            try:
                result = transfer_draft(destination, token, prepared)
            except HTTPError as exc:
                if exc.code != 422:
                    raise
                result = {"status": "review", "reasons": ["destination_validation_failed"]}
            results.append({"gers_id": prepared["record"]["gers_id"], **result})
    else:
        for offset in range(0, len(records), 100):
            result = preview_batch(destination, token, records[offset:offset + 100])
            results.extend(result["items"])
    print(json.dumps({"status": "draft_transfer" if args.transfer else "preview_only", "items": results}, indent=2))


if __name__ == "__main__":
    main()
