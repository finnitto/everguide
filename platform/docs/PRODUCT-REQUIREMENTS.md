# Waylanta product requirements

**Reviewed 16 December 2026.** This is the agreed product direction and a working implementation assessment, not production acceptance. See [technical requirements and milestones](TECHNICAL-REQUIREMENTS.md) for what is implemented and what remains.

## Purpose

Help bereaved families find clear, compassionate and independent UK guidance, make arrangements at their own pace and discover relevant local services. Provide useful family-facing guidance free of charge. Show sources, uncertainty and the difference between a directory listing and an independently assessed recommendation.

## Family journey

- Offer practical steps for the first days, funeral arrangements and later weeks and months, plus grief support and links to trusted organisations. Review nation-specific legal and service guidance against authoritative sources.
- Provide an optional checklist with a clear route to relevant guidance and back. Explain that its progress is stored in the user's browser and is not synced or private from other users of that device.
- Provide accessible, responsive navigation and interaction across public and admin pages.

## Directory and pricing

- Find funeral directors and other supported locations by town, postcode or radius, with an interactive map where location data is available. Retain search context when users return from profiles.
- Let families compare up to three funeral-director branches. Show available prices with service, price basis, source, retrieval date and review status. Do not present an unknown price as zero or imply all provider costs are included.
- Arrange directory categories around funeral care, places, gatherings, personalisation and remembrance. Clearly mark coverage limitations. Online memorial services do not require a fabricated local address.
- Deterministic HTML and text-PDF extraction must work without an OpenAI API key. Auto-approve only source-backed, unambiguous eligible prices; keep conflicting amounts and conditions for review. The current implementation has limited source-row rules; OCR and complete price coverage are not implemented.

## Discovery, evidence and publication

- Overture supplies automated imports for funeral directors, direct cremation providers, repatriation specialists, cemeteries, crematoria and natural burial grounds. Verified local-authority sources also support independent publication of cemeteries, crematoria and natural burial grounds. Preserve GERS, release and contributor/source lineage. Verify that the category and location are appropriate; incorrect source classifications are exceptions, not proof of ineligibility.
- Automatically approve eligible candidates for enrichment and publication when the relevant evidence and safeguards are satisfied. Website availability, enrichment approval, price results and public publication are distinct states. Missing website access alone must not be presented as proof a place does not exist.
- Use first-party operator and council evidence to corroborate identity and propose corrections. Corrected fields must retain original Overture data, the source and review trail. Conflicting, stale or insufficient evidence stays in review. **This end-to-end correction path remains to be completed.**
- Consolidate confirmed duplicates without losing source IDs. Distinguish a different branch from a duplicate or a different brand sharing a domain. Existing reviewer-confirmed linking is not comprehensive automatic consolidation.
- Admins need separate publication and enrichment queues, clear hold reasons and actionable status; archive and restore candidates and pending price rows with a recorded reason. Archiving does not itself change publication or approval.

## Business participation and sustainability

A business absent from Overture can register; an existing business can request a claim. Verify authority before granting branch-scoped access. Let verified providers submit updates and prices for review, and offer secure single-use recovery. Other local-service categories are registration or claim-led under the current source policy. Their coverage may be incomplete, and upcoming categories must be clearly identified.

Explore optional subscriptions only after testing demand. Keep free listings useful and fairly ranked; disclose commercial relationships and label any future advertising. Payment features and a real business cohort are not yet established.

## Acceptance priorities

1. Complete and validate source-backed corrections, branch identity and duplicate consolidation on the current pilot, including safeguards for incorrect addresses, nearby sites and historical locations.
2. Reprocess eligible candidates after deploying the tested changes, compare outcomes with the prior pilot and inspect representative published and held records against their sources.
3. Measure price extraction and standard-service mapping quality across representative HTML and PDFs; investigate stale, conflicting and ambiguous evidence.
4. Validate registration, claims, verification, updates and recovery with a small consenting cohort.
5. Complete coverage, accessibility, editorial, operational, privacy and production-readiness checks before wider launch.

The local pilot and working tree are development evidence, not proof of nationwide coverage or production readiness. See [release history](../CHANGELOG.md), [technical milestones](TECHNICAL-REQUIREMENTS.md) and [workflow diagrams](WORKFLOWS.md).
