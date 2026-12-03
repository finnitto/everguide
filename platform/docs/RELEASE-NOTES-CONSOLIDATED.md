# Waylanta consolidated release notes

**Snapshot:** 3 December 2026, through application commit `cce39a2` on `main`. This consolidates the maintained `platform/` tree and selected earlier release notes. It is a historical summary, not a new version declaration: `platform/VERSION` remains `2.8.0`. Older notes and changelog entries remain available for provenance; where they conflict, the dated current [technical requirements](TECHNICAL-REQUIREMENTS.md) and [handover](DEVELOPMENT-HANDOVER.md) take precedence.

## Current capabilities

### Family journey

- Rebranded the public portal to Waylanta and developed a bereavement-support journey covering immediate steps, funeral arrangements, later practical matters and grief support.
- Added separate stage pages, an optional device-local checklist, links from checklist items to relevant guidance, and navigation back to the checklist. The checklist is not synced between devices.
- Refined accessible navigation, responsive layouts and the directory experience. Guidance is a support resource and must continue to be checked for national differences and changes.

### Directory and transparency

- Published funeral-director search supports postcodes, postcode districts, places and radius, with an internal fallback, map, profile and retained search context. Availability depends on published branch data and location services.
- Cards and profiles show available package prices, source/review information and practical questions. Up to three branches can be compared and printed; browser storage retains selection IDs.
- The portal distinguishes source attribution and review states from an independent inspection or recommendation. Price and service completeness varies.

### Import, enrichment and publication

- Official Overture Places is the only automated funeral-director candidate-import source. Candidate release and contributor provenance are retained; Companies House is excluded from the current Overture assessment and enrichment workflow.
- Candidate reassessment uses Overture-supplied URLs, first-party and network/robots checks, bounded redirects, exception handling, progress tracking and scoped retry controls. Enrichment approval, price extraction and publication are separate states.
- Guarded automatic Overture publication is implemented behind configuration. The setting's presence does not mean it is enabled in every environment.
- Deterministic HTML and text-PDF price extraction requires no OpenAI key. High-confidence standard package prices may be automatically approved with an explicit label and expiry; other evidence remains unverified or awaits review. Scanned PDFs require further capability.

### Business accounts

- Added a separate provider-registration and claim path. A business need not appear in Overture. Reviewers verify authority before activating branch-scoped access; new businesses are drafted and England funeral-director publication is separate.
- Verified businesses can update branch contact details and submit fixed GBP prices. Price submissions require review; a replacement supersedes the old evidence only on approval.
- Reviewer-verified account recovery issues an expiring, single-use code and invalidates sessions after reset. Delivery is currently manual. Other local-service categories can register as drafts but do not yet have public directory workflows.

### Technical and validation baseline

- The maintained stack uses Next.js, FastAPI, Celery, Redis and PostgreSQL/PostGIS. Migrations `0025`–`0027` introduce business request, account/access/session and recovery records.
- A local deployment was updated to migration `0027_business_recovery`; the business pages and API health endpoint responded. An isolated PostgreSQL/Redis exercise covered new registration, publication, price replacement and recovery; 18 focused API/authentication tests passed for the deployment. A frontend production build passed with an existing CSS autoprefixer warning.
- These checks are not a comprehensive production security, accessibility or real-world service-coverage acceptance. No production launch or current live record counts are asserted by this document.

## Selected recent history

| Date | Commit | Change |
| --- | --- | --- |
| 3 Dec 2026 | `cce39a2` | Business registration, branch claims, account recovery, provider price submission and reviewer controls. |
| 3 Dec 2026 | `d35abd1` | Guidance/checklist refinements and directory provenance, questions and comparison improvements. |
| 2 Dec 2026 | `4cbd287` | Waylanta public portal and directory refresh. |
| 2 Dec 2026 | `56ce4f0` | Deterministic price auto-approval and exception handling. |
| 2 Dec 2026 | `c09b6f8` | Directory discovery and publication review improvements. |
| 1 Dec 2026 | `2b0f1a1` | Guarded automatic Overture publication. |
| 30 Nov 2026 | `a1fec13` | Shared-domain identity-conflict handling for group websites. |

Earlier release-specific notes remain at `platform/RELEASE-NOTES-*.md`; [the historical changelog](../CHANGELOG.md) records the older release sequence. Historical references to sole Overture publication, old status counts, disabled switches or old UI labels should not be treated as current configuration. Refer to [workflow diagrams](WORKFLOWS.md) and [milestones](TECHNICAL-REQUIREMENTS.md#proposed-milestones-and-exit-criteria) for the current position.
