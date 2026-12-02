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
