# Automatic price review

The deterministic enrichment worker can automatically approve a narrow class of
prices from an approved provider source. It requires HTTPS on the permitted
domain, a page identified as a standardised price list, a fixed positive GBP
package price and an exact, independently preserved source row for an attended
funeral, unattended funeral, unattended burial or unattended cremation. HTML
and text-based PDF pages are supported. Other extracted prices remain pending
for review, with a machine-readable reason. No model or external AI is used.

The status is `auto_approved`, distinct from a human `approved` decision.
The public label says the price was automatically checked and not reviewed by a
person. This check does not guarantee the price is correct, current, comparable
with another provider, or inclusive of third-party fees. An audit event records
the rule version and candidate. Each decision expires after 90 days; expired
automatic prices are hidden and appear in the price exception queue.

When enrichment inspects the same source page again, a previously automatic
price that no longer appears moves to `requires_update` and is hidden. Manual
decisions are not replaced by automatic processing. Fetch failures or pages
that were not inspected do not withdraw a price, so the expiry remains the
fallback. Reprocessing or a later enrichment run is needed to apply these rules
to existing evidence; this change does not itself start a bulk job. Scheduled
refresh of expired prices is not yet implemented.

## PDF and freshness safeguard — 4 December 2026

A small source comparison found that some PDFs split individual numeric glyphs and align multiple price columns. Previous positioned extraction could bind £4 to a £499 amount or combine descriptions from different columns. Parser v5 refuses split-number fragments and generic multi-column rows without sufficient structure; its standard single-column PDF path remains supported. A recheck of one example returned the clearly bound £999 professional fee and held ambiguous rows instead of guessing. This limited comparison does not establish overall precision or coverage.

Unreviewed deterministic PDF evidence from older parser versions is hidden from public price responses until refreshed with the corrected parser or reviewed. This does not delete or change stored evidence or hide a manually reviewed price solely because of parser version. A 4 December database snapshot found 57,313 such pending PDF rows across 936 providers and 1,313 branches; these are raw evidence counts, not a count of prices previously displayed. Unreviewed deterministic evidence older than 180 days is also excluded from public responses until refreshed. Exact indistinguishable duplicate rows are suppressed only in the public response; underlying provenance is retained. Option, source page, quotation and inclusions/exclusions remain distinct.

A read-only aggregate can be generated with `python -m app.price_quality_audit`. Reprocessing should be staged and monitored: a completed refresh does not prove that every PDF row could be parsed, and older evidence must not be removed merely because a source was unavailable.

Unreviewed deterministic zero amounts are also withheld from public display pending review: the sample includes both genuinely free items and malformed extracts. This does not delete evidence and does not suppress an explicitly reviewed zero price.

Parser v6 also recognises “from” as a starting-price qualifier only when it immediately precedes the amount. Earlier unreviewed HTML rows with unsupported “from” labels, and v1 excerpts containing multiple amounts that cannot be associated reliably with a service, are held from public responses. The underlying evidence remains available for review. Two diagnostic providers were refreshed with v6; this is not a full reprocessing run.
