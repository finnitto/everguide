# Waylanta release history

This is the single maintained release history for `platform/`. The `release_v2.8.0/` tree is a historical packaged snapshot, not the maintained application. Historical entries describe their own point in time; see [technical requirements](docs/TECHNICAL-REQUIREMENTS.md) for current implementation and outstanding work.

## Working-tree baseline committed 11 December 2026

The implementation and documentation baseline following `048ada3` was committed as `2c9236a`; version remains `2.8.0`. Local preview has candidate and price review archives, a bounded new-listing workflow, council place checks and reviewer-confirmed duplicate linking. The deterministic price rules include certain additional service rows when their evidence qualifies. A 48-candidate local pilot completed; its counts are a point-in-time observation, not national coverage. Evidence-backed field corrections, automated duplicate consolidation and further branch conflict handling remain unfinished. Local changes and preview deployment are not a new released version or a production deployment.

## Previously consolidated history

# Waylanta consolidated release notes

**Snapshot:** 3 December 2026, through application commit `cce39a2` on `main`. This consolidates the maintained `platform/` tree and selected earlier release notes. It is a historical summary, not a new version declaration: `platform/VERSION` remains `2.8.0`. Earlier notes and changelog entries are reproduced below for provenance; where they conflict, the dated current [technical requirements](docs/TECHNICAL-REQUIREMENTS.md) and [handover](docs/DEVELOPMENT-HANDOVER.md) take precedence.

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

Earlier release-specific notes and the historical changelog are reproduced below. Historical references to sole Overture publication, old status counts, disabled switches or old UI labels should not be treated as current configuration. Refer to [workflow diagrams](docs/WORKFLOWS.md) and [milestones](docs/TECHNICAL-REQUIREMENTS.md#milestones-and-exit-criteria) for the current position.


## Earlier changelog

# Changelog

## Current consolidated snapshot — 3 December 2026

The consolidated [release notes](CHANGELOG.md), [technical requirements and milestones](docs/TECHNICAL-REQUIREMENTS.md), and [workflow diagrams](docs/WORKFLOWS.md) cover the Waylanta portal, directory, Overture ingestion/enrichment, automatic price review and verified business registration through commit `cce39a2`. These notes do not declare a new version; `VERSION` remains `2.8.0`.

The 2.8.0 and earlier entries below are historical. In particular, verified business registration is now a separate controlled listing source and older sole-publication-path claims no longer describe all current functionality.

## 2.8.0 — Overture-first identity provenance and controlled publication

- Establishes Overture Places as the sole initial discovery source and authoritative source for published branch name, street address, locality, postcode and coordinates; GERS ID and Overture release/contributor/licence lineage are retained.
- Retires independent Google Places, Companies House-led and company-website discovery, caller-supplied Overture candidate imports, and direct provider/branch creation. Publication is reserved for the Overture approval worker.
- Adds reviewer-authenticated Overture-to-Companies House links in additive migration `0021_overture_company_links`. Migration `0022_branch_overture_provenance` adds optional verified-link provenance to website-derived branch proposals; it is not a prerequisite for direct Overture-first publication.
- Implements `overture-first-approval-v2.0`: missing Companies House corroboration, absent/unreachable website, robots restriction, absent branch mention or missing telephone alone does not block a valid Overture candidate.
- Uses Companies House as a material conflict source only after an explicit reviewer-verified link. Registered-office differences and legal/trading-name variants alone are not conflicts.
- Accepts website conflicts only from reachable, robots-permitted first-party evidence. A branch-postcode mismatch is material only when the structured street and locality identify the same Overture branch; a different branch on the provider's website is not a conflict for this branch.
- Requires source-level licence, deterministic service classification, complete Overture street/locality and valid UK postcode, official ONS England point-in-polygon, duplicate/collision checks and a final publication write-boundary guard.
- Keeps `AUTO_APPROVE_PROVIDERS=false`, `OVERTURE_AUTO_PROCESS=false` and `OVERTURE_SCHEDULED_TASKS_ENABLED=false` as defaults. CI uses a disposable stack with feed access and all processing/publication switches disabled.
- Requires reviewer authentication for administrative reads and mutations. Review found and closed gaps in observation creation, source-permission listing and website-check listing; regression coverage was added. Audit actor attribution uses the authenticated reviewer.
- Preserves provider/branch/source-observation/audit writes atomically and does not overwrite existing provider/branch fields.
- Adds migration `0023_stage3_evidence` with independent pricing, membership and regulatory evidence records, source provenance, provider/branch scope, validity/freshness and reviewer decisions.
- Represents limited companies, LLPs, partnerships and sole traders as provider business forms without requiring an invented Companies House link. Adds a persisted, idempotent and four-attempt manual revalidation ledger; transient failures do not alter evidence status.
- The Stage 3 API accepts reviewer-entered evidence only. It does not fetch external sources, infer NAFD/SAIF membership or FCA applicability, alter Overture identity fields or publish providers. See `docs/STAGE3-EVIDENCE-DATA-DICTIONARY.md`.
- Applies reviewer authentication at the router boundary to all internal admin APIs; only public directory search and health/readiness endpoints remain unauthenticated. Adds route-introspection and credential validity/revocation tests.
- Adds an in-memory reviewer-token sign-in to the admin frontend; all admin API requests include the Bearer token, and sign-out/reload/HTTP 401 clears it. Adds reviewer credential provisioning, rotation, revocation and incident guidance in `docs/REVIEWER-CREDENTIAL-OPERATIONS.md`.
- Adds deterministic release packaging from the maintained `platform/` tree with fixed ZIP timestamps/member order, required-file/version checks, integrity and secret/local-data exclusions, SHA-256 sidecar and source-commit package manifest. GitHub Actions uploads the archive and sidecars for 14 days.
- Extends the disposable Docker check to downgrade migration `0023_stage3_evidence` to `0022_branch_overture_provenance`, upgrade back to `0023`, and verify the evidence tables and provider business-form column. This rehearsal uses only the isolated CI PostgreSQL volume.
- Excludes development patch helpers `stage1_api_patch.py` and `stage1_task_patch.py` from the release ZIP, with regression coverage, in addition to environment/credential files and local data.
- Validation: GitHub Actions run #183 passed 179 API tests, Python compile, frontend lint/TypeScript/production build, corrected deterministic archive/exclusion checks and artifact upload. The 155-file, 382,181-byte ZIP has SHA-256 `6791eeffafdc1bf93ade92cc75f96ccb2beecbae74d44f19819bca6867cbd64c`; the checksum and source-commit package manifest are supplied as sidecars.
- The same run passed disposable PostgreSQL migration 0023 downgrade to 0022 and forward upgrade to 0023, checking all evidence tables and provider business-form metadata. Automatic approval, Overture feed/processing and scheduled tasks remained disabled.
- Validation: GitHub Actions [run #147](https://github.com/finnitto/everguide/actions/runs/44151136460) passed 176 API tests, Python compile, frontend lint/TypeScript/production build, and isolated Docker integration through `0023_stage3_evidence`, with automatic approval, feed, processing and scheduled tasks disabled.
- Validation: GitHub Actions [run #110](https://github.com/finnitto/everguide/actions/runs/44137685301) passed 171 API tests, Python compilation, frontend lint/TypeScript/production build and isolated Docker migration/integration through `0023_stage3_evidence`. The disposable stack verified automatic approval, Overture feed/processing and scheduled tasks remained disabled, API readiness, reviewer credential forwarding, admin HTTP 200, idle worker and empty Beat schedule. No persistent database was migrated and no live candidate was processed or published.

## 2.7.4 — First-party website classification and persistent ONS boundaries

- Separates attributed discovery URLs from verified provider-owned websites; excludes third-party directories, listing pages, news and company-record pages from first-party verification.
- Only matching first-party website evidence can populate the verified website field; search-result mismatches no longer become identity conflicts.
- Adds a persistent, integrity-checked ONS boundary cache shared across candidate batches and worker restarts.
- Adds bounded retries for incomplete downloads, timeouts and TLS transport errors without disabling certificate verification.
- Keeps publication fail-closed when official boundary verification is unavailable and changes application/Compose publication defaults to disabled.
- Adds a daily bounded enrichment retry sweep (initial assessment plus at most three retries after 2, 7 and 21 days); exclusions and exception-review records are not automatically retried.
- Adds audit-safe daily reconciliation for import runs stuck for over 24 hours: stale claims are recovered, pending work is resumed, and empty orphaned runs are closed without deleting history.
- No database migration; adds a dedicated `ons_boundary_cache` named volume.

## 2.7.3 — Overture candidate batch query fix

- Applies the scheduled import-run filter before SQLAlchemy `order_by()` and `limit()`, fixing candidate processing failures before the first batch.
- Adds a regression test for processing with a specific Overture import run ID.
- No schema migration or data deletion. Automatic publication remains governed by `AUTO_APPROVE_PROVIDERS`.

## 2.7.2 — Overture ingestion recovery and diagnostics

- Persists the scheduled Celery task ID on its import run and resumes the same run after late-ack redelivery or transient failure, rather than creating a new permanently-running run on each retry.
- Reuses the newest unfinished scheduled run for the release when recovering runs created by v2.7.1, which did not persist scheduled task IDs.
- Adds task lifecycle, DuckDB query-start, batch and completion logs; stores batch progress metadata and England record counts on the import run.
- Makes source-observation creation idempotent when a GERS record is encountered again during a resumed import run.
- Retains the native DuckDB GEOMETRY extraction (`ST_X(geometry)`, `ST_Y(geometry)`) and removes the unsafe JSON conversion of the taxonomy struct.
- No database migration. Existing PostgreSQL and Redis volumes are preserved; keep `AUTO_APPROVE_PROVIDERS=false` while validating the feed.
- Validation: Python syntax/compile and ZIP integrity checks; focused pytest could not be executed in this offline packaging environment because Celery and psycopg test dependencies are not installed. Live Overture S3/Parquet and ONS calls were not run.

## v2.5.1 — Conservative candidate-quality validation

- Adds reusable, deterministic classification for funeral-director candidates and adjacent services, with explicit adjacent-service signals taking precedence over broad source taxonomy labels.
- Adds UK telephone normalisation, postcode validation, same-branch duplicate fingerprints and suggested provider grouping while preserving separate branch records.
- Adds a local Thurrock Overture review tool using the official ONS December 2025 boundary (E06000034); outputs are review-only and do not modify the database.
- Flags postcode/coordinate conflicts, duplicate coordinate variance and same-provider multi-branch relationships for human review.
- Prevents fuzzy character similarity alone from inflating identity scores for unrelated Companies House and website names.
- Adds regression tests for adjacent-service classification, branch identity, duplicate detection, postcode conflicts and review-only behaviour.
- No database migration; no provider or branch records are automatically created, merged, deleted or published.

## v2.4.4 — Identity assessment resilience and conservative scoring

- Prevents promotional page descriptions from being stored as trading names; only concise candidate labels within the 240-character field limit are accepted, with original extracted data retained in evidence.
- Replaces relevance-driven confidence inflation with a conservative evidence-priority score capped at 0.75; known directories and adjacent sectors such as pet cremation and funeral-plan services are capped at 0.20. Scores are explicitly not probabilities or proof of provider identity.
- Excludes adjacent-sector signals from branch proposals. Existing pending branch proposals that fail the stricter reassessment are moved to `needs_more_evidence`; accepted/rejected human decisions are not changed.
- Isolates unexpected per-company processing errors with database savepoints, records an audit event and continues the batch. Runs finish as `completed_with_errors` when any company failed, rather than losing the remaining national assessment.
- Reprocesses pending identity/branch proposals idempotently; original website leads and extracted evidence remain intact. No provider or branch is created or published.
- No schema migration.

## v2.4.3 — Docker Desktop proxy-aware web builds

- Pass Docker Desktop's local HTTP proxy to the web dependency-install build stage by default, fixing environments where direct container egress is unavailable.
- Keep proxy values build-time-only; they are not copied into the runtime image or application environment.
- Add a BuildKit npm cache mount to reduce repeat downloads and improve recovery from interrupted builds.
- Allow other build environments to override `HTTP_PROXY` and `HTTPS_PROXY`; set both to empty values to disable the local proxy defaults.
- No database schema or data changes.
- Dependency installation still uses the existing pinned `package.json`; a lockfile has not yet been introduced.

# Changelog

## 2.7.4 — First-party website classification and persistent ONS boundaries

- Separates attributed discovery URLs from verified provider-owned websites; excludes third-party directories, listing pages, news and company-record pages from first-party verification.
- Only matching first-party website evidence can populate the verified website field; search-result mismatches no longer become identity conflicts.
- Adds a persistent, integrity-checked ONS boundary cache shared across candidate batches and worker restarts.
- Adds bounded retries for incomplete downloads, timeouts and TLS transport errors without disabling certificate verification.
- Keeps publication fail-closed when official boundary verification is unavailable and changes application/Compose publication defaults to disabled.
- Adds a daily bounded enrichment retry sweep (initial assessment plus at most three retries after 2, 7 and 21 days); exclusions and exception-review records are not automatically retried.
- Adds audit-safe daily reconciliation for import runs stuck for over 24 hours: stale claims are recovered, pending work is resumed, and empty orphaned runs are closed without deleting history.
- No database migration; adds a dedicated `ons_boundary_cache` named volume.


## 2.7.1 - PostgreSQL Alembic revision-length fix

- Fixes API startup failure on PostgreSQL by shortening migration 0020's Alembic revision identifier to `0020_overture_feed` (18 characters), within the default `alembic_version.version_num VARCHAR(32)` limit.
- Keeps the migration filename and parent revision unchanged; the migration remains additive and creates the same Overture tables and indexes.
- No database reset, manual SQL, data deletion or Docker volume changes are required. A failed PostgreSQL migration transaction is rolled back and can be retried by the normal API startup command.
- Bumps application, web and Compose version metadata to 2.7.1.

## 2.7.0 - Scheduled England-wide Overture Places feed

- Adds daily Celery Beat polling of Overture's authoritative STAC catalogue and idempotent detection of new Places releases.
- Queries the latest cloud-hosted Places GeoParquet in place using pinned DuckDB, HTTPFS and spatial extensions; does not download the full global release.
- Scans a broad England bounding box and filters candidates against validated ONS December 2025 English county/unitary-authority geometry before ingestion.
- Identifies potential funeral-related records using Overture taxonomy and name signals, then upserts by GERS ID with contributor-level licence, record ID, release and retrieval provenance.
- Extends the evidence-led automatic approval rules to England-wide candidates rather than applying Thurrock-only postcode/boundary checks.
- Processes candidates in bounded, resumable Celery batches and prevents an endless retry loop for records awaiting additional evidence.
- Replaces the admin CSV-upload workflow with feed monitoring, last-check/release status and diagnostic check/retry controls. The old CSV API remains for compatibility only.
- No new database migration; uses the existing Overture tables introduced in migration 0020.
- Feed polling and ingestion require outbound access to Overture STAC/S3, ONS ArcGIS and DuckDB extension distribution.

## 2.6.3 - Overture production verification and publication pipeline

- Adds durable Overture import runs and GERS-keyed candidate records with contributor-level source/licence provenance, release metadata, retrieval timestamps and audit events.
- Adds Celery-backed Overture import and evidence-processing jobs, official ONS Thurrock polygon validation, safe first-party website verification and optional Brave Search website discovery.
- Automatically creates and publishes eligible providers and branch records in one transaction after service, licence, boundary, identity, address, telephone, confidence and collision checks pass.
- Supports multiple verified branches under the same provider identity without overwriting existing branch details; duplicate branch locations and ambiguous parent/provider identities remain exceptions.
- Adds Overture import, status, candidate and run-history API endpoints plus an admin CSV import and monitoring section.
- Adds migration `0020_overture_production_pipeline`; migration is additive and does not reset existing provider data.
- The CSV adapter is production-connected, but direct downloading/querying of the complete Overture Parquet release is not included yet.

## 2.4.1
- Tightened identity confidence so third-party directory results cannot receive high identity confidence from search relevance alone.
- Restricted branch proposals to complete UK addresses extracted from structured business data on non-directory domains.
- Preserved original website candidate rows and evidence; no provider or branch publication is performed.
- Kept telephone values as text when transferring extracted evidence into branch proposals.


## 2.2.4
- Pause the whole enrichment batch immediately on HTTP 429, transient HTTP 5xx, authentication/permission errors, network errors or timeouts.
- Preserve the current candidate status and profile data when a transient service condition interrupts a run.
- Mark the run `interrupted`, record the reason and audit the processed count; a later run resumes only failed and unprocessed candidates.
- Pace successful profile requests at 1.1 seconds, including 404 responses, and remove blind per-candidate retries after a rate limit.
- Keep previous-company-name lookup out of the critical path and correct the admin UI wording.
- No schema migration, provider creation, branch creation or publication.

## 2.2.3 — Web container bind-address correction
- Explicitly sets `HOSTNAME=0.0.0.0` in the production web image. Next.js standalone server otherwise inherited Docker's injected container hostname and bound only to the container interface, causing the loopback Docker health check to fail.
- Keeps the existing loopback health check; no health-check masking.
- No database migration or data changes. Companies House enrichment remains paused until separately verified.


## 2.2.2 — Companies House enrichment recovery
- Removed the failing previous-company-names request from the critical profile lookup path; previous names remain optional and existing values are preserved.
- Added conservative request pacing and bounded HTTP 429 retries using Retry-After when provided, with exponential backoff otherwise.
- Failed and not-requested candidates remain eligible for a subsequent enrichment run; completed profiles are not fetched again.
- Added migration 0016 to mark an interrupted enrichment run as interrupted after a worker termination, without modifying candidate/profile data.
- No provider, branch, or publication records are created.

## 2.2.1
- Fix Candidate TypeScript definition for profile enrichment status.
- Fix ESLint flat-config handling for eslint-config-next 15.5.6 by treating exported configs as config objects rather than iterables.
- No database migration; preserves the v2.2.0 schema and imported Companies House data.

# Changelog

## 2.7.4 — First-party website classification and persistent ONS boundaries

- Separates attributed discovery URLs from verified provider-owned websites; excludes third-party directories, listing pages, news and company-record pages from first-party verification.
- Only matching first-party website evidence can populate the verified website field; search-result mismatches no longer become identity conflicts.
- Adds a persistent, integrity-checked ONS boundary cache shared across candidate batches and worker restarts.
- Adds bounded retries for incomplete downloads, timeouts and TLS transport errors without disabling certificate verification.
- Keeps publication fail-closed when official boundary verification is unavailable and changes application/Compose publication defaults to disabled.
- Adds a daily bounded enrichment retry sweep (initial assessment plus at most three retries after 2, 7 and 21 days); exclusions and exception-review records are not automatically retried.
- Adds audit-safe daily reconciliation for import runs stuck for over 24 hours: stale claims are recovered, pending work is resumed, and empty orphaned runs are closed without deleting history.
- No database migration; adds a dedicated `ons_boundary_cache` named volume.


## 2.6.3 - Overture production verification and publication pipeline

- Adds durable Overture import runs and GERS-keyed candidate records with contributor-level source/licence provenance, release metadata, retrieval timestamps and audit events.
- Adds Celery-backed Overture import and evidence-processing jobs, official ONS Thurrock polygon validation, safe first-party website verification and optional Brave Search website discovery.
- Automatically creates and publishes eligible providers and branch records in one transaction after service, licence, boundary, identity, address, telephone, confidence and collision checks pass.
- Supports multiple verified branches under the same provider identity without overwriting existing branch details; duplicate branch locations and ambiguous parent/provider identities remain exceptions.
- Adds Overture import, status, candidate and run-history API endpoints plus an admin CSV import and monitoring section.
- Adds migration `0020_overture_production_pipeline`; migration is additive and does not reset existing provider data.
- The CSV adapter is production-connected, but direct downloading/querying of the complete Overture Parquet release is not included yet.

## 2.0.0 — Companies House-led discovery foundation

- One-time PostgreSQL migration clears the early development provider directory, branches, Google Places observations, website discovery/verification records, correction proposals, source permissions and related discovery activity.
- Preserves the PostgreSQL database, schema, Alembic migration history, Redis infrastructure and application configuration.
- Records a system reset event in the audit table.
- Adds Companies House candidate and import-run tables.
- Adds a server-side Companies House Public Data API importer using advanced company search, active status and SIC 96030 by default.
- Imports company number, registered name, status, type, SIC codes, registered-office address and profile link as candidate evidence only.
- Does not create providers, branches or published directory entries from company-register records.
- Explicitly does not treat a registered office as a funeral-home branch.
- Replaces the legacy admin dashboard with a Companies House discovery console, import status and candidate list.
- Disables the legacy weekly regional discovery schedule.
- Adds `COMPANIES_HOUSE_API_KEY` and `COMPANIES_HOUSE_SIC_CODES` configuration.

### Important limitations

- SIC 96030 is a discovery filter, not proof that a company operates as a funeral director. It includes other funeral-related activities.
- Companies House does not cover sole traders and ordinary partnerships in the same way as registered companies. Independent discovery remains a required supplementary source.
- This release imports active UK company-register results for the configured SIC code; it does not yet verify England operating locations, official websites, branches or funeral-director status, and does not publish providers.
- The first import requires a Companies House API key. API credentials are stored server-side in `.env`.


## 2.1.0 — Companies House classification and enrichment foundation
- Added explainable, conservative name-based candidate triage: likely funeral director, related service, directory/comparison, holding/group, and uncertain.
- Added classification confidence, reason and timestamp to each Companies House candidate.
- Added admin action and summary for bulk classification. Classification never creates or publishes provider records.
- Exposed API page size and unique candidate count on import history to make pagination completeness auditable.
- Confirmed the API supports up to 5,000 results per page; import records response pagination metadata and continues until total_results is reached.
- Added migration 0014_ch_classify.


## 2.2.0 — Companies House profile enrichment

- Added resumable background enrichment of active Companies House candidates with official company profiles and previous company names.
- Added profile enrichment status, completion and failure metrics to admin.
- Kept legal-entity enrichment separate from provider creation, branch discovery and publication.
- Added migration `0015_ch_profiles`.

## 2.3.0 — Companies House-linked website discovery foundation
- Adds a separate website-discovery run and candidate model linked to each Companies House legal-entity candidate.
- Searches active, profile-enriched likely-funeral-director and uncertain candidates using the configured Brave Search API, in resumable batches of 25.
- Verifies up to two strongest HTTPS leads per company using existing public-host, robots.txt, response-size and no-redirect safeguards.
- Stores search provenance, result metadata, verification outcome, content digest and minimised extracted business identity signals; response page bodies are discarded and personal email fields are not retained.
- Pauses safely on search-provider or unexpected errors and supports resuming without re-searching completed candidates.
- Does not create or publish providers, branches, addresses, prices or public listings. Registered-office addresses are query context only.
- Requires SEARCH_PROVIDER=brave and BRAVE_SEARCH_API_KEY.
- Adds migration 0017_company_websites; existing candidate/profile data is preserved.


## 2.4.0 — Website identity and branch review

- Adds company-level identity review records derived from existing website leads.
- Consolidates repeated leads by company and canonical domain for review while preserving every original lead and verification attempt.
- Adds review-only branch proposals only when a website extraction explicitly supplies a complete address and marks it complete. Registered-office data is never used to create a branch proposal.
- Adds idempotent review-queue preparation, summary/list endpoints, decision endpoints and audit events.
- Adds an admin panel for preparing and inspecting identity and branch review queues.
- No provider or branch records are created or published.
- Adds migration `0018_identity_branch_review`; existing Companies House candidates and website leads are preserved.

## v2.4.2 — England-only resumable identity assessment

- Replaced synchronous identity queue preparation with a Celery-backed assessment run, processed in committed batches of 25 Companies House candidates.
- Added persistent run progress, counters, last committed candidate cursor, failure detail, and a resume endpoint. Re-running is idempotent and preserves human decisions.
- Restricted branch proposals to complete structured addresses with positive England postcode/country evidence. Scottish, Welsh, Northern Irish and ambiguous cross-border postcode areas are excluded; unconfirmed geography is skipped for review rather than guessed.
- Require the page carrying structured address evidence to be on the same domain as the website declared by that structured data, and exclude known directory domains.
- Numeric telephone values are omitted rather than rendered as corrupted numbers; textual phone values are preserved.
- Added `GET /api/v1/identity-review/runs` and `POST /api/v1/identity-review/runs/{run_id}/resume`.
- No provider or branch records are created or published. Existing source leads and evidence are not deleted.

## 2.5.0 — Identity matching and evidence quality

- Identity triage now compares extracted website identity with the Companies House legal name; unrelated name matches are capped at 20%.
- Third-party directories and adjacent services are capped at 10% and remain discovery leads only.
- Stronger identity scores require same-domain declared website evidence plus name alignment; scores remain triage aids, not approval probabilities.
- Branch eligibility continues to require complete England address evidence on the same official domain as the declared business website; directory sources cannot establish branch identity.
- Duplicate branch proposals for the same company and normalized address are retained but secondary pending records are moved to `needs_more_evidence` with a link to the retained canonical proposal.
- Existing pending identity reviews are reassessed in place; accepted/rejected human decisions are not overwritten. Existing evidence is retained.
- No migration, provider creation, branch publication, Companies House import, or paid search is triggered by this release.


## 2.6.0 — Thurrock provider verification pilot

- Adds provider-group and branch-candidate verification registers from the ONS-boundary Thurrock quality review.
- Adds a formatted Excel workbook with Provider Review, Branch Review, Evidence Log, Decision Log and Evidence Standards sheets.
- Adds reviewer guidance covering source permissions, provider activity, trading status, provider identity, operating branches, addresses, postcodes and contact details.
- Adds a completeness validator that blocks verified provider/branch outcomes when required evidence and parent-provider approval are missing.
- Preserves all source observations; duplicate and address conflicts remain review-only.
- Keeps the pilot offline and separate from the Everguide database and public directory. No provider/branch creation, merge, deletion or publication.
- No database schema migration.


## 2.6.1 — Automation-first provider approval

- Implements deterministic automatic provider and first-branch creation/publication for high-confidence first-party provider website evidence.
- Requires explicit Schema.org `FuneralHome`, complete UK address and postcode, telephone, matching candidate/structured website domain, meaningful Companies House/provider name alignment, configured confidence threshold and no provider/branch collision.
- Routes incomplete, conflicting, ambiguous, low-confidence and duplicate cases to an administrator exception queue with machine-readable reasons.
- Adds accepted source observations and audit events for automatic provider, branch and candidate decisions.
- Defaults automatic approval to enabled; adds `AUTO_APPROVE_PROVIDERS` and `AUTO_APPROVAL_MIN_CONFIDENCE` controls.
- Exposes automatic approval settings and outcome counts in the discovery summary.
- Keeps the Thurrock Overture workbook as an exception-review aid; source-derived candidates are not auto-published while licence/permission remains unresolved.
- No new database migration.


## 2.6.2 - Overture evidence-led approval

- Added a deterministic Overture candidate assessment ruleset that treats Overture confidence as provenance, not proof.
- Added source-level licence checks, Thurrock postcode/boundary checks, independent first-party evidence requirements, and duplicate/branch exception handling.
- Added a reproducible assessment CLI for the supplied Thurrock Overture snapshot and regression tests.
- Explicitly documents that this release does not yet perform production DB ingestion/publication for Overture; no record is published from the offline CSV.


## Historical individual release notes


---

### RELEASE-NOTES-2.5.1.md

# Everguide v2.5.1 release notes

This is a full source release intended to be extracted directly over an existing
Everguide project directory.

## Included

- Full current Everguide application source and configuration templates.
- Conservative candidate-quality classification and review-only helpers.
- Thurrock Overture review script and the 16-row Overture candidate input export.
- Existing count-only Google Places Aggregate scripts.
- Updated documentation, changelog and release version.

## Not included

- `.env` and other secret-bearing environment files (only `.env.example` is included).
- PostgreSQL data directories, database dumps, SQLite databases and Docker volumes.
- Git metadata, Python bytecode/caches, pytest caches, Node dependencies and build outputs.
- Generated `google_analysis/quality_review` outputs.

## Database and deployment

- No new Alembic migration is introduced by v2.5.1.
- The existing API startup command still runs `alembic upgrade head`.
- Back up PostgreSQL before replacing files and restarting containers.
- Never run `docker compose down -v` when preserving the existing database volume.

## Validation performed while preparing this release

- 27 focused API tests passed (identity rules, identity assessment safety and candidate-quality tests).
- 2 Overture review-script tests passed.
- Python syntax checks passed for all changed Python modules and scripts.
- The review script completed a 16-row functional smoke test using a rectangular bounding-box fixture. That fixture is not an authoritative Thurrock boundary; the actual user run will fetch the ONS polygon before geographic conclusions are produced.
- The complete API test suite was not run here because this build environment lacks the Redis and Celery runtime dependencies; run the full suite in the project's Docker/API environment.


---

### RELEASE-NOTES-2.6.0.md

# Everguide v2.6.0 — Provider Verification and Branch Review

## Purpose

This milestone starts the controlled Thurrock verification pilot. It converts the completed ONS-boundary candidate-quality review into human-reviewable provider and branch registers with an evidence trail and a conservative decision gate.

## Included

- `google_analysis/verification_pilot/thurrock_verification_workbook.xlsx`
- Provider verification register: 9 suggested groups, including one group held for a location conflict
- Branch verification register: 13 funeral-director candidate observations
- Evidence log and decision log templates
- Reviewer guide and evidence standards
- Offline scripts to rebuild registers/workbook and validate proposed decisions
- Original candidate quality CSV, summary and pilot report for traceability

## Pilot findings carried forward

- 16 candidate observations reviewed.
- 13 funeral-director candidate observations fall inside the ONS Thurrock boundary.
- 12 rows are geographically eligible pending provider verification; Desmond Maguire Funeral Directors remains held because postcode `G73 2AW` conflicts with the Thurrock point location.
- 3 adjacent-service observations remain excluded from the funeral-director category: memorial/masonry, celebrant and cemetery.
- Fenix Funeral has two addresses sharing phone/domain and requires an explicit branch relationship decision.
- Todd Funeral Services has two possible same-branch observations with coordinate variance and requires duplicate/address review.
- West & Coe and Co-op Funeralcare each have multiple candidate addresses; each address must be verified separately.

## Safety and scope

- No new Alembic migration.
- No production database access from pilot scripts.
- No providers or branches created, merged, deleted or published.
- No Google Places business details used.
- Source licence/terms must be cleared before operational reuse or publication of Overture-derived data.
- The workbook's initial decisions are pending/not checked. No candidate is pre-approved.

## Validation

- Register generation: 16 input rows, 9 provider groups, 13 branch candidate rows.
- Workbook generation completed.
- Validator smoke test correctly reports `NO_VERIFICATION_DECISIONS` for untouched templates.
- Full API suite not rerun; application changes are limited to version metadata and admin release label, with no API/model/migration changes.


---

### RELEASE-NOTES-2.6.1.md

# Everguide v2.6.1 — Automation-first provider approval

## Purpose

Corrects the v2.6.0 pilot's manual-first emphasis and implements a conservative automatic approval path. Automation is the default; administrators are reserved for exceptions.

## Included

- Deterministic provider auto-approval ruleset `provider-auto-approval-v1.1`.
- Automatic creation and publication of a provider and its first branch when explicit first-party Schema.org `FuneralHome` evidence passes every quality, completeness, confidence, domain and duplicate gate.
- Accepted source observation and audit events for the provider, branch and candidate.
- Exception routing with machine-readable reasons for incomplete, low-confidence, conflicting, duplicate or ambiguous candidates.
- Configurable `AUTO_APPROVE_PROVIDERS` (default `true`) and `AUTO_APPROVAL_MIN_CONFIDENCE` (default `0.94`).
- Discovery summary metrics for auto-approved providers and exception/not-eligible candidates.
- Thurrock workbook retained as an exception-review tool for Overture-derived observations; those observations are not auto-published while source permissions remain unresolved.

## Guardrails

- Only explicit `FuneralHome` structured data qualifies for automatic publication; generic `LocalBusiness` evidence is exception-only.
- Requires complete UK street/locality/postcode and telephone, matching website domain and no exact name/domain/postcode/telephone collision.
- Existing providers and branches are never overwritten, merged or deleted by auto-approval.
- Page bodies are discarded; selected facts and content digest are retained.
- Directory approval is independent of professional membership, FCA status and price approval.
- robots.txt is not treated as a data reuse licence; commercial source terms/legal basis still require review.

## Database and deployment

No new Alembic migration. Existing model/migration already supports extracted structured evidence, source observations, provider/branch records and audit events. Back up PostgreSQL before deployment, preserve `.env` and Docker volumes, and do not run `docker compose down -v`.

## Validation

Focused tests cover automatic eligibility, generic structured-data exception, incomplete address, duplicate provider/branch, domain mismatch, global disable switch and confidence threshold. Full API suite could not be run in the build environment because `psycopg`, `celery` and `redis` runtime dependencies are unavailable; run the full suite in the Docker environment after deployment.


---

### RELEASE-NOTES-2.6.2.md

# Everguide v2.6.2 - Overture evidence-led approval

## Included

- Overture first-class candidate assessment ruleset (`overture-auto-approval-v1.0`).
- Independent first-party evidence, source contributor licence, official boundary, identity and branch safeguards.
- Assessment CLI and generated Thurrock CSV/JSON assessment reports.
- Seven regression tests covering confidence-only rejection, successful evidence pass, adjacent-service exclusion, out-of-area postcode, unknown licence, duplicate conflict and missing boundary.

## Current Thurrock snapshot result

Sixteen records assessed: 10 awaiting enrichment, 3 exceptions and 3 excluded. Zero auto-approved. This is expected because the supplied snapshot does not include independent first-party verification evidence or official point-in-boundary confirmation. The Overture confidence score alone cannot approve records.

## Important integration limitation

This release implements the decision rules and assessment tooling, but does not yet connect Overture ingestion and approval to the production database publication transaction. A report outcome of `auto_approved_eligible` is not a live published record. No production records are created or changed by the assessment tool.

## Upgrade safety

- No database migration is included.
- No `.env`, database files, backups or Docker volumes are included.
- Extract over the existing project without replacing `.env`.
- Do not run `docker compose down -v`.


---

### RELEASE-NOTES-2.6.3.md

# Everguide v2.6.3 — Overture production verification and publication pipeline

## Included

- Durable Overture import runs and GERS-keyed candidate records.
- Source observations retain Overture release, contributor dataset/provider, contributor record IDs, licence metadata and retrieval dates.
- Celery-backed import and automatic evidence-processing pipeline.
- Official ONS Thurrock boundary (E06000034) point-in-polygon validation; fail closed if the official boundary cannot be retrieved or validated.
- Safe first-party HTTPS verification reusing Everguide's SSRF-aware website checker, robots.txt gate and transient page-body handling.
- Optional Brave Search discovery for candidates without a usable Overture website, when `BRAVE_SEARCH_API_KEY` is configured.
- Automatic provider and branch publication when every configured evidence gate passes.
- Existing provider/branch collision safeguards, with safe addition of separately verified branches under the same exact provider identity and website domain.
- API endpoints and admin UI for Overture import, processing, status, candidate outcomes and run history.
- Additive Alembic migration `0020_overture_production_pipeline`.

## Automatic approval requirements

Overture existence confidence is retained only as provenance. Publication requires an accepted contributor licence, candidate funeral-director classification, official point-in-Thurrock confirmation, independent first-party website access permitted by robots.txt, explicit funeral-sector evidence, a complete branch address, matching postcode and telephone, first-party confidence at or above the configured threshold (default 0.94), aligned business identity and no duplicate/provider/branch conflict.

Provider and branch creation, source observation acceptance and audit events are committed atomically. Existing provider or branch fields are not overwritten. Price publication remains separate.

## Import

Use the Overture Places section on `/admin` to select and import a CSV export, or run:

```powershell
python google_analysis/import_overture_to_everguide.py `
  --input google_analysis/overture_candidates.csv `
  --release 2026-10-15
```

The API accepts up to 5,000 rows per request; the UI batches larger files. Imported rows are automatically queued for processing.

## Known scope limitation

The live database, Celery and publication integration is implemented for Overture CSV exports. Direct downloading and spatial querying of the full Overture Places Parquet release is not yet implemented; this release must not be described as a continuously refreshed Overture feed. The optional search fallback requires `BRAVE_SEARCH_API_KEY`. Candidates without verified evidence remain in enrichment or exceptions; they are never published by default assumptions.

## Database and deployment safety

- New additive migration: `0020_overture_production_pipeline`.
- Back up PostgreSQL before deployment.
- Preserve `.env`, PostgreSQL data and Docker volumes.
- Extract the full ZIP over the project root and run `docker compose up -d --build`.
- Do not run `docker compose down -v`.
- No production database was accessed during package creation.

## Validation

- API test suite: 89 passed using SQLite and local Celery/Redis test doubles because the package environment did not contain `psycopg`, `celery` or `redis`.
- Overture approval and pipeline tests cover import provenance, automatic publication, boundary fail-closed behaviour, branch grouping and API import queuing.
- Python syntax compilation passed.
- CSV importer smoke test passed against a local HTTP test server; all 16 Thurrock rows were submitted and contributor JSON decoded.
- Docker Compose YAML parsing passed with PyYAML. Docker Compose configuration resolution, actual PostgreSQL/Alembic execution, Docker image builds and frontend production build were not run in this environment.


---

### RELEASE-NOTES-2.7.0.md

# Everguide v2.7.0 — Scheduled England-wide Overture Places feed

## Included

- Daily Celery Beat check of the official Overture STAC catalogue.
- Automatic latest-release detection; unchanged releases are not rescanned.
- DuckDB 1.4.3 with HTTPFS and spatial extensions to query cloud-hosted Places GeoParquet in place.
- England bounding-box scan followed by official ONS county/unitary-authority point-in-polygon filtering.
- Funeral-related taxonomy/name candidate discovery and GERS-keyed upsert.
- Contributor-level source IDs, dataset/provider, licence, release and retrieval provenance.
- England-wide evidence assessment and automatic publication using first-party website evidence and existing safeguards.
- Bounded 20-record verification batches with continuation for unprocessed records without repeatedly cycling candidates awaiting more evidence.
- Admin feed monitoring replaces the routine CSV upload panel. Legacy CSV API retained for compatibility only.

## Normal operation

- Celery Beat checks STAC daily at 04:30 Europe/London by default.
- When a new release appears, Everguide queries only the Places feature type over an England bounding box, then filters exact candidate coordinates against ONS England polygons.
- New releases are ingested once and candidates are upserted by GERS ID.
- Overture confidence is retained only as place-existence provenance; it is never used as approval proof.
- First-party evidence, source licence, identity, address, phone, boundary and collision rules still gate publication.
- Admin users monitor releases, outcomes and exceptions. They do not need to upload a CSV.

## Configuration

```dotenv
OVERTURE_FEED_ENABLED=true
OVERTURE_FEED_DAILY_HOUR=4
OVERTURE_FEED_DAILY_MINUTE=30
OVERTURE_FEED_BATCH_SIZE=500
OVERTURE_AUTO_PROCESS=true
AUTO_APPROVE_PROVIDERS=true
AUTO_APPROVAL_MIN_CONFIDENCE=0.94
```

`BRAVE_SEARCH_API_KEY` remains optional but enables independent website discovery when Overture has no usable website.

## Database and deployment safety

- No new Alembic migration; existing migration `0020_overture_production_pipeline` is used.
- Back up PostgreSQL before deployment.
- Preserve `.env`, PostgreSQL data and Docker volumes.
- Extract the full ZIP over the project root and run `docker compose up -d --build`.
- Do not run `docker compose down -v`.
- The release package contains no `.env`, database, backup or volume files.

## Validation

- Full API test suite: 97 passed using SQLite and lightweight Celery/Redis test doubles. The environment did not contain the production database driver or Celery/Redis packages, and outbound package installation was unavailable.
- Overture feed tests cover STAC release validation, GERS/source provenance mapping and idempotent release checks.
- Python compilation and Docker Compose YAML parsing are run separately.
- Live DuckDB/S3 Parquet query, ONS service integration, actual PostgreSQL migration, Docker image builds and frontend production build were not run in this environment. Those runtime integrations must be confirmed after deployment before treating the scheduled feed as operational.

## Known limitations

- Discovery depends on Overture taxonomy/name signals and may miss a funeral director whose record has neither a relevant taxonomy nor name term.
- The broad bounding box is only a query optimisation; ONS geometry is required to confirm England scope.
- Absence from a later Overture release does not automatically close or delete a provider.
- The feed checks for new releases daily but scans England only when a new release is detected.


---

### RELEASE-NOTES-2.7.1.md

# Everguide v2.7.1 — PostgreSQL migration startup fix

## Problem fixed

Everguide v2.7.0 used the Alembic revision identifier `0020_overture_production_pipeline` (33 characters). PostgreSQL's default `alembic_version.version_num` column is `VARCHAR(32)`, so Alembic could not write the new revision after running migration 0020. The API startup command consequently exited before Uvicorn started and Docker marked the API unhealthy.

## Change

- Changes the revision identifier to `0020_overture_feed` (18 characters).
- Preserves the migration's parent (`0019_identity_assessment_runs`), filename, upgrade operations, downgrade operations, tables and indexes.
- Keeps the migration additive; no database reset or manual SQL is needed.
- Updates application, web and Compose version metadata to 2.7.1.

## Upgrade

1. Back up PostgreSQL as usual.
2. Extract this full replacement ZIP over the existing project root. Preserve `.env`.
3. Run `docker compose up -d --build`.
4. Check `docker compose logs --tail=100 api` and `docker compose ps`.

Do not run `docker compose down -v`, delete volumes, or manually alter `alembic_version`. The failed migration shown in the v2.7.0 logs is a PostgreSQL transactional DDL failure; the migration transaction should have rolled back, leaving the database at revision `0019_identity_assessment_runs`. The corrected revision will be applied by the normal startup command. If startup still fails, stop and share the new API logs before attempting any manual database operation.

## Validation

- Migration revision length asserted to be at most 32 characters.
- Alembic migration graph checked for a single head and correct parent link.
- Python compile and focused Overture migration/API tests run where dependencies are available.
- No live production database was accessed during packaging.


---

### RELEASE-NOTES-2.7.2.md

# Everguide v2.7.2 — Overture ingestion recovery and diagnostics

## Why this release

The v2.7.1 Overture feed could leave import runs marked `running` after worker interruption. Celery uses late acknowledgements, so a task can be redelivered with the same task ID; the feed did not persist that ID on scheduled import runs and could create another run instead of resuming the existing one. It also emitted too little progress information to distinguish a slow remote Parquet scan from a stalled task.

## Changes

- Scheduled feed runs now store the Celery task ID and reuse the matching run on redelivery/retry.
- When recovering v2.7.1 data, the feed adopts the newest unfinished scheduled run for the same release rather than creating another.
- Adds logs around STAC lookup, ONS boundary retrieval, DuckDB setup/query submission, each fetched batch and completion/failure.
- Stores batch counts, last-batch timestamp and England record count in run metadata.
- Avoids duplicate Overture source observations when a GERS record is re-read as part of the same resumed run.
- Keeps `ST_X(geometry)` / `ST_Y(geometry)` for DuckDB's native GEOMETRY type and does not call `to_json()` on the taxonomy struct.

## Upgrade

1. Preserve your existing `.env` file. Keep `AUTO_APPROVE_PROVIDERS=false` while the Overture pipeline is being validated.
2. Extract this complete replacement ZIP over the existing project root. Do not replace `.env`.
3. Run `docker compose up -d --build`.
4. Check `docker compose logs --since=10m --timestamps worker` and `http://localhost:8000/api/v1/overture/imports`.

No migration is added. Do not run `docker compose down -v`, delete volumes, reset PostgreSQL, or manually edit Alembic history. The package does not include `.env`, PostgreSQL data or Redis data.

## Validation and limitations

- Python source and tests are syntax-compiled.
- ZIP contents and release metadata are checked.
- Focused pytest execution was blocked because this offline packaging environment does not have Celery and psycopg installed; no claim of passing runtime tests is made.
- No live Overture S3/GeoParquet scan, ONS request, Docker build or frontend production build was run here.
- This release improves recovery and observability; it does not claim that the live Overture query has completed successfully.


---

### RELEASE-NOTES-2.7.3.md

# Everguide v2.7.3 — Overture candidate batch query fix

## Fix

- Fixes scheduled Overture candidate processing by applying the import-run filter before SQLAlchemy `order_by()` and `limit()`. The previous ordering raised `Query.filter() being called on a Query which already has LIMIT or OFFSET applied`, causing imported releases to fail before processing the first candidate.
- Adds a regression test for the scheduled processing path where `run_id` is supplied.
- Keeps candidate processing bounded to 1–50 records per Celery task and preserves the existing GERS-keyed, idempotent ingestion behaviour.
- No database migration. No provider data, historical runs, PostgreSQL volumes or Redis data are deleted.
- Automatic publication remains controlled by `AUTO_APPROVE_PROVIDERS`; keep it set to `false` while validating the pipeline.

## Validation

- Python syntax compilation and focused pytest are run separately and reported with the package.
- Live Overture Parquet/ONS requests and Docker build are not run in the packaging environment.


---

### RELEASE-NOTES-2.7.4.md

# Everguide v2.7.4

## Overture website evidence and boundary reliability

- Treat Overture website values as attributed discovery leads, not proof that a domain is provider-owned. Known directory, listing, news/company-record and search-result pages are excluded from first-party website verification.
- Search for a provider-owned HTTPS website independently; only a page whose extracted business name, postcode and telephone match the Overture candidate is accepted as first-party evidence. Search-result mismatches are discarded rather than promoted to identity conflicts. A mismatch on the candidate's own non-directory URL remains an exception signal.
- Preserve the original discovery URL and its classification in the candidate evidence while keeping it separate from the verified provider website.
- Cache validated ONS England and Thurrock boundary geometry in a dedicated Docker named volume across 20-record task batches and worker restarts. Cache files include source URL, retrieval timestamp, schema version and SHA-256 digest; malformed, modified or expired cache entries are rejected.
- Retry transient ONS transport, incomplete-read and TLS verification failures with bounded backoff. TLS certificate and hostname verification remain enabled. Boundary failure remains fail-closed for publication.
- Change automatic publication defaults to disabled in application configuration and Docker Compose. Existing `.env` values remain authoritative.
- Adds a bounded enrichment retry cycle (initial assessment plus at most three retries after 2, 7 and 21 days); unresolved identity/branch exceptions and exclusions are not retried.
- Adds daily stale-run reconciliation: recover old unclaimed candidates, resume incomplete work, and close orphaned runs with explicit audit events; no history is deleted.
- No database migration and no changes to existing provider, branch, PostgreSQL or Redis data. The new `ons_boundary_cache` Docker volume stores only validated boundary cache files.

## Validation

- Automated tests cover third-party lead filtering, first-party website matching, persistent boundary cache integrity/expiry and bounded ONS retries.
- Python compile passed; 113 API tests passed using SQLite and local Celery/Redis test shims. This is not a substitute for running against the production dependency set.
- Docker image build was not run (Docker unavailable); frontend build was not run (`node_modules` absent); live ONS/Overture calls were not run. These checks remain for the target installation.


---

### RELEASE-NOTES-2.7.6.md

# Everguide 2.7.6 — Manual-first validation controls

## Changes
- Added `OVERTURE_SCHEDULED_TASKS_ENABLED`, defaulting to `false`, to independently control Celery Beat registration.
- Kept manual/on-demand Overture API actions separate from scheduled execution.
- Exposed scheduled-task state in the Overture status endpoint.
- Updated Compose, environment example and operating documentation.
- Updated API application version default and Compose override to 2.7.6.

## Intended validation configuration
- `OVERTURE_FEED_ENABLED=true`: manual feed check remains available.
- `OVERTURE_SCHEDULED_TASKS_ENABLED=false`: no Overture Beat schedules registered.
- `OVERTURE_AUTO_PROCESS=true`: a manually completed import can automatically queue candidate processing.
- `AUTO_APPROVE_PROVIDERS=false`: normal development does not publish automatically.

No database schema changes or migrations are included. Existing `.env` and Docker volumes must be preserved.


---

### RELEASE-NOTES-2.7.7.md

# Everguide 2.7.7 — Unified approval policy foundation

## What changed

- Added `app.approval_policy`, a shared, deterministic and side-effect-free approval gate for common first-party evidence requirements.
- Integrated both the website/Companies House provider approval adapter and the Overture approval adapter with the shared policy.
- Kept source-specific rules in their adapters: Schema.org FuneralHome and Companies House name relationship checks remain distinct from Overture service classification, contributor licence checks and Overture provenance checks.
- Versioned the adapters as `provider-auto-approval-v1.2` and `overture-auto-approval-v1.1`; both report `shared-provider-approval-v1.0`.
- Added an explicit official-England-boundary requirement to the provider/Companies House approval evaluator. It fails closed unless `point_in_england=True`; points outside England are rejected. Existing task callers do not yet provide this evidence, so those records remain unpublished and reason-coded pending boundary integration.
- Kept the v2.7.6 manual-first scheduling setting: Overture scheduled tasks remain disabled by default.

## Validation

- Targeted approval suite: **24 passed**.
- Python compile check: **passed**.
- Full API test collection: **not completed**. The packaging environment lacks `psycopg`, `celery` and `redis`; 12 test modules failed collection for those missing dependencies. No full-suite pass is claimed.
- No production database was accessed. Frontend and Docker builds were not run.

## Remaining work

1. Wire authoritative ONS England point-in-polygon evidence into every Companies House and website publication path.
2. Add end-to-end tests for each discovery adapter, atomic publication, retry/idempotency and worker interruption.
3. Run the full suite and PostGIS-backed integration tests in the project dependency environment before enabling production automation.


---

### RELEASE-NOTES-2.7.8.md

# Everguide 2.7.8 — Website discovery provenance and evidence repair

## What changed

- Preserves the original Overture website as a distinct discovery lead; discovered alternatives are recorded separately and never overwrite the source record.
- Expands rejection of obvious third-party sources as provider-owned website candidates, including social networks, public company registers, news and notice pages, job/careers pages, directories and document URLs.
- Records each attempted website with its URL, discovery source, search query (where applicable), technical verification status, final URL, page title, content digest, robots result and any extracted structured identity fields.
- Persists selected structured identity evidence (business name, address components, postcode, telephone, email, schema type, service signals and confidence) for review. Full page bodies remain discarded.
- Retains mismatched search results as audit evidence only; they are not promoted as the candidate's official website. A mismatched original Overture website remains explicitly reason-coded for human review.
- Clarifies that technical reachability alone is not business identity verification.
- Adds regression tests for third-party URL filtering, mismatched search-result provenance and original Overture identity mismatches.

## Approval and safety

- No automatic approval threshold or publication gate has been relaxed.
- Name, postcode and telephone identity matching remains strict for first-party website acceptance.
- Automatic approval remains disabled by default; existing deployment settings are not changed by this release.
- No database migration is required; additional evidence is stored in the existing JSON evidence field.
- No imports, enrichment jobs, publication actions or production database operations were run while building this archive.

## Validation status

- Python `compileall`: passed.
- Three regression tests added but not executed in this build container because `celery`, `redis` and `psycopg` are unavailable and package installation was blocked by network restrictions.
- Full API test suite, frontend build and Docker build: not run in this build container.
- The 121 API tests previously reported for v2.7.7 do not constitute validation of v2.7.8. Run the full suite in the project's dependency environment before deployment.

## Recommended validation sequence

1. Run the full API suite in the existing project virtual environment.
2. Review the new `website_discovery_attempts` and `extracted_identity_evidence` fields on synthetic test candidates.
3. Reassess a small, manually selected sample of existing Overture candidates in a non-production database, without publication.
4. Compare URL provenance, official-site match rate, branch identity evidence and reason-code distribution against the v2.7.7 baseline.
5. Only after sign-off, consider a controlled re-enrichment run with automatic approval and scheduled ingestion still disabled.
