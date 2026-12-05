# Waylanta product requirements and milestones

**Working baseline:** 4 December 2026. This document describes agreed requirements and current development work; it is not a declaration of production readiness. The local portal contains uncommitted changes beyond GitHub `main`.

## Purpose and principles

Help bereaved families navigate UK practical tasks, funeral arrangements, grief support and remembrance at their own pace. Use concise, empathetic language, show sources and limitations, and let families choose independently. Keep family guidance free. Do not imply that a listing is an endorsement, or allow paid placement to distort ordinary ranking.

## Family journey and directory

- Provide three stages of practical guidance, nation-specific official links, optional browser-local checklist progress, item-specific highlighted guidance and a return route.
- Provide funeral-director location/radius search, map, profile, source-backed prices and comparison of up to three branches. Retain search state and distinguish unknown, unverified and reviewed information.
- Organise related services around funeral care and specialist help; funeral places; gatherings; personalisation; remembrance; and online remembrance. Present available factual information and explain gaps. Online platforms do not require a fabricated location.
- Make service categories inclusive of florists, printers, memorial providers, caterers, musicians, AV and livestreaming, celebrants, repatriation, cemeteries, crematoria, natural burial grounds, transport and venues. A listing does not assert that every provider offers funeral-specific work.

## Sources, approval and prices

Overture is the sole automated funeral-director discovery source. Verified direct business registration is a separate route and must work for businesses absent from Overture. Preserve GERS, release, contributor and source lineage. Automatically approve enrichment and publication when evidence satisfies applicable safeguards; route obvious conflicts to exceptions. Never equate approval for enrichment with a completed enrichment or publication.

Use Overture-supplied websites, safe bounded redirects and deterministic extraction for HTML and text-based PDFs; no OpenAI API key is required. Respect website access and robots restrictions. Retain source, retrieval date, service, amount, basis and option details; distinguish human-reviewed, automatically checked and unverified evidence. Do not expose prices that cannot be bound safely to a service. Scanned PDFs need separate OCR assessment.

## Businesses and ethical sustainability

Providers can request a claim or submit a new listing, subject to independent reviewer verification of authority. Access is branch-scoped; new listings remain drafts until a separate publication decision. Providers may update their contact information and submit prices for review. Recovery codes are short-lived and single-use, with sessions revoked after use. Manual verification and delivery are current limitations.

Optional subscriptions may fund useful business tools after a pilot demonstrates demand. Free listings must remain useful and fairly ranked; clearly identify any future paid promotion or commercial relationship. Payments and advertising are not yet implemented.

## Current milestones and acceptance criteria

| Milestone | Next deliverable | Acceptance criteria |
| --- | --- | --- |
| Related-service quality | Reconcile the 62 classification changes and 92-record Thurrock pilot; improve website category evidence and detect duplicates. | Published links are not silently recategorised; ambiguous cases remain auditable exceptions; a representative sample demonstrates useful precision before wider import. |
| Funeral-price quality | Measure source coverage and mapping using representative HTML and PDF material; resolve unsafe, stale and duplicate evidence. | Labels and amounts remain bound to their original service and source; unsafe legacy extracts are held; reviewed records remain auditable; coverage and unresolved cases are reported. |
| Provider onboarding | Simulate and then pilot registration, claims, competing claims, verification, listing updates, price review and recovery. | Access is granted only to the verified branch; withdrawn or conflicting claims are held; recovery is single-use and expires; actual businesses have not been contacted without permission. |
| Expand coverage | Improve location, source and publication quality before enabling the related-services feed beyond the bounded pilot. | Categories remain separate and measured against agreed thresholds; absence from a directory is not treated as proof of absence. |
| Production readiness | Security, accessibility, privacy, retention, observability, backup/restore, deployment and support. | Operational and product owners approve a tested production plan. A temporary public link is not production hosting. |

See [technical requirements](TECHNICAL-REQUIREMENTS.md), [development handover](DEVELOPMENT-HANDOVER.md) and [related-services pilot](RELATED-SERVICES-PILOT.md) for implementation and snapshot details.

## Source policy — 5 December 2026

Overture intake, automatic assessment and publication focus on funeral directors, direct cremation providers, cemeteries, crematoria and natural or woodland burial grounds. Florists, celebrants, musicians, memorial providers, caterers, printers and all other related services participate through verified business registration or verified claims. Existing source records and access grants are retained. Public related-service searches require an accepted registration or verified branch claim; the directory may be incomplete. Do not imply Overture provides full coverage or endorsement.

Related-service categories with no currently visible published listings show a coming-soon message, practical questions and a business registration link. Categories with listings remain searchable; an empty local search offers a wider radius and explains that other options may exist. Availability counts follow the public listing visibility policy, not all stored businesses, and lookup errors remain distinct from an empty result. Core funeral and burial-place categories remain searchable even if their count is zero.

The service directory retains its journey cards. A card whose services have no visible published listings is marked “Adding soon”; on mixed cards only the unavailable service choices are muted and marked with a clock icon. Available choices use higher contrast; cards provide hover, focus and selected states. Upcoming choices remain accessible and lead to guidance and registration information. Availability refreshes when the page is revisited, and search errors must not be represented as an empty category.
