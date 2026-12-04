"""Read-only aggregate quality report for stored price evidence.

Counts are evidence rows, not verified market coverage. Does not fetch websites,
change review decisions, publish providers or deduplicate stored records.
"""
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from app.database import SessionLocal
from app.models import PricingEvidence
from app.pricing_enrichment import PRICE_PARSER_VERSION, SAFE_PDF_PARSER_VERSIONS


def price_quality_report(db, now=None):
    now = now or datetime.now(timezone.utc)
    statuses, categories, formats = Counter(), Counter(), Counter()
    providers, branches = set(), set()
    stale_unreviewed = old_pdf = zero_amount = unreviewed_zero = duplicates = 0
    seen = set()
    for row in db.query(PricingEvidence).yield_per(1000):
        statuses[row.review_status] += 1
        categories[row.service_category or "unknown"] += 1
        provenance = (row.evidence_payload or {}).get("provenance") or {}
        source_format = provenance.get("source_format") or "unknown"
        formats[source_format] += 1
        providers.add(row.provider_id)
        if row.branch_id: branches.add(row.branch_id)
        zero_amount += row.amount == 0
        retrieved = row.source_retrieved_at
        if retrieved and retrieved.tzinfo is None: retrieved = retrieved.replace(tzinfo=timezone.utc)
        pending_rules = row.review_status == "pending" and provenance.get("extraction_method") == "deterministic_rules"
        stale_unreviewed += bool(pending_rules and (not retrieved or retrieved < now - timedelta(days=180)))
        is_pdf = source_format == "pdf" or urlsplit(row.source_url or "").path.lower().endswith(".pdf")
        old_pdf += bool(pending_rules and is_pdf and provenance.get("parser_version") not in SAFE_PDF_PARSER_VERSIONS)
        unreviewed_zero += bool(pending_rules and row.amount == 0)
        if pending_rules:
            key=(row.provider_id,row.branch_id,row.service_category,row.service_name,row.fee_type,str(row.amount),str(row.amount_upper),row.price_basis,row.option_group_name,row.source_url,provenance.get("source_page_number"),row.evidence_excerpt,json.dumps(row.includes or [],sort_keys=True),json.dumps(row.excludes or [],sort_keys=True))
            if key in seen: duplicates += 1
            else: seen.add(key)
    return {"evidence_rows":sum(statuses.values()),"providers_with_any_evidence":len(providers),"branches_with_any_evidence":len(branches),
            "status_counts":dict(statuses),"category_counts":dict(categories),"format_counts":dict(formats),
            "stale_unreviewed_over_180_days":stale_unreviewed,"old_unreviewed_pdf_rows_held":old_pdf,
            "zero_amount_rows":zero_amount,"unreviewed_zero_rows_held":unreviewed_zero,"strict_identical_unreviewed_extra_rows":duplicates,
            "note":"Row counts are not unique services, confirmed prices, or public listing coverage."}


if __name__ == "__main__":
    db=SessionLocal()
    try: print(json.dumps(price_quality_report(db),indent=2,default=str))
    finally: db.close()
