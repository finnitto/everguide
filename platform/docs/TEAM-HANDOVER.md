# Waylanta — engineering and operations handover

**Prepared:** 11 December 2026
**Repository:** [finnitto/everguide](https://github.com/finnitto/everguide)
**Verified GitHub `main`:** `2c9236a38dcfa6ebea16114490949a576d25ae96` at handover preparation
**Maintained application:** `platform/`
**Version file:** `2.8.0`
**Status:** development / local pilot; Render production has not been provisioned or validated in this work.

This document is the starting point for the receiving product, engineering and operations team. Its counts and environment observations are snapshots, not live guarantees. Recheck source, runtime switches, database and infrastructure before operating. Internal identifiers and service names may still use **Everguide**; the public brand is **Waylanta**.

## 1. Product purpose and agreed direction

Waylanta supports bereaved families in the UK with practical steps after a death, funeral arrangements, a browser-local checklist, grief support and a searchable directory. Families should see clear, compassionate, source-backed information without being pressured or led to believe that a listing is an endorsement.

Agreed principles:

- Overture Places is the sole automated candidate-import source for funeral directors, direct cremation providers, repatriation specialists, cemeteries, crematoria and natural burial grounds. Council and operator sites corroborate candidates; Overture coverage of each category is not guaranteed.
- Other categories—such as florists, venues, caterers, celebrants and memorial services—are intended to join through verified registration or claims. A business need not appear in Overture to register.
- Enrichment and publication are separate. Most suitable candidates should proceed automatically when the relevant safeguards pass; ambiguous or conflicting cases go to review. Never interpret “approved for enrichment” as published, fully verified or successfully priced.
- Prices are extracted deterministically from supported HTML and text-based PDFs; OpenAI is not required. Label sources, dates, service and review state. Do not treat an absent price as zero or as a full funeral cost.
- Family guidance remains free. No payment-based distortion of ordinary ranking or implied recommendation. Subscription and advertising ideas are not implemented or approved for launch.

The director and place directory currently focuses on England; guidance references can cover UK nations and require continuing source review. See [product requirements](PRODUCT-REQUIREMENTS.md).

## 2. What is in the repository

| Location | Purpose |
| --- | --- |
| `platform/apps/web` | Next.js public journey, search/map, profiles, comparison, business and reviewer pages. |
| `platform/apps/api` | FastAPI, SQLAlchemy models, Alembic migrations, Overture processing, deterministic prices and tests. |
| `platform/apps/api/app/celery_app.py` | Celery task registration, schedules and feature-flagged sweep/watchdog configuration. |
| `platform/docker-compose.yml` | General local stack; inspect configuration before use. |
| `platform/docker-compose.fresh-preview.yml` | Isolated preview, normally web `localhost:3001` and API `localhost:8001`; explicitly targets a separate database supplied through environment configuration. |
| `render.yaml` | Proposed staging-first Render Blueprint, not a record of deployed infrastructure. |
| `platform/RENDER_DEPLOYMENT.md` | Hosting preparation, settings, migration and draft handoff limitations. |
| `platform/docs/TECHNICAL-REQUIREMENTS.md` | Current technical requirements, milestone outcomes and exit criteria. |
| `platform/CHANGELOG.md` | Consolidated maintained release history. |
| `platform/docs/REPOSITORY-FILES.md` | Path-sorted non-ignored file catalogue, including historical copies. |
| `release_v2.8.0/` | Historical packaged snapshot. Do not treat it as the maintained codebase. |

The repo contains historical backups, patches and dated reports; their existence does not mean they are active code or current status. The committed file catalogue should be regenerated after future repository changes. `WORKFLOW_DIAGRAMs.docx` is a historical artefact; use the dated caveats in [workflow diagrams](WORKFLOWS.md) and current technical requirements.

## 3. Architecture and data boundaries

```mermaid
flowchart LR
  Family[Family browser] --> Web[Next.js public portal]
  Admin[Reviewer browser] --> Web
  Business[Business browser] --> Web
  Web --> API[FastAPI]
  API --> DB[(PostgreSQL and PostGIS)]
  API --> Queue[(Redis / Key Value)]
  Beat[One Celery Beat scheduler] --> Queue
  Queue --> Worker[Celery worker]
  Worker --> DB
  Worker --> Overture[Overture STAC / GeoParquet]
  Worker --> Sources[Permitted provider and council sources]
```

Core records have distinct roles: Overture candidates carry source identity and assessment; providers and branches represent directory entities; evidence records retain provenance and review state; business accounts and branch grants govern provider access; audit events record significant actions. Raw Overture values are not independent verification. A first-party website or council source can corroborate a record but must not silently overwrite conflicting information.

Reviewer endpoints use configured hashed bearer credentials. Business accounts use separate authentication and branch-scoped grants. Keep secrets outside Git; use the receiving organisation's approved secrets manager and verified out-of-band access handover. Do not include passwords, recovery codes, customer records or local connection strings in this document.

## 4. Current local pilot and known gaps

On 11 December 2026, the isolated database `waylanta_fresh_20261207` reported Alembic revision `0029_price_review_archives`. A bounded pilot from Overture release `2026-11-18.0` processed **48 candidates**. The observed result was **26 published and 22 unpublished**. Initial publication run 2 published 24 and held 11; council evidence run 3 matched two of ten checked places; run 4 published those two. These counts may change and do not represent nationwide coverage.

The pilot exposed important unresolved issues:

1. **Source-backed corrections are incomplete.** A candidate with a generic name, wrong postcode or outdated address needs an auditable correction workflow that preserves the Overture original and source. Corrections are not yet consistently applied across assessment, geocoding, draft creation, publication and UI.
2. **Branch and classification rules need work.** The East Hill Lilley funeral-director candidate is held because the Overture taxonomy conflicts with its name; a separate London Road candidate was published and its current details need verification. Distinguish a verified new branch from a stale address and from a different business on a shared domain.
3. **Duplicate consolidation is partial.** Admins can record a reviewer-confirmed candidate duplicate while retaining source IDs; this is not comprehensive automatic merging. The Northfleet cluster and Co-op example require careful candidate-to-existing-listing reconciliation. Preserve audit and avoid changing an unrelated or already-published branch.
4. **Council evidence is incomplete.** Some official pages are not discovered or parsed; absence of a match is not proof that a place is invalid. Examples include Watling Street and Stone. Randalls Park has a significant candidate coordinate conflict that should remain held pending correction.
5. **Prices and PDFs are incomplete.** In one pilot, 24 price checks ended in 10 completed, 9 no prices found, 4 blocked and 1 review required. These are check outcomes, not a measure of price precision. A PDF font-encoding warning was observed. Scanned PDFs require separate OCR work.
6. **Latest fixes and tests require target verification.** The committed source includes evidence-preservation and website-extraction updates. Do not assume a long-running preview image was rebuilt from the same commit. Check image, deployed revision and database migration independently.

No automatic correction or branch matching improvement should be represented as completed until the corresponding code, tests, deployment and data reprocessing are verified. See [technical milestones](TECHNICAL-REQUIREMENTS.md#milestones-and-exit-criteria).

## 5. Candidate workflow and operating controls

```mermaid
flowchart TD
  A[Official Overture release] --> B[Filter candidate classes and retain GERS/source lineage]
  B --> C[Assess geography, source, identity and potential duplicates]
  C -->|Eligible| D[Approve for enrichment]
  C -->|Ambiguous or conflicting| E[Exception review]
  D --> F[Optional website and price enrichment]
  D --> G[Independent publication checks]
  E -->|Verified resolution and reassessment| G
  G -->|Pass| H[Publish branch]
  G -->|Hold| I[Publication review queue]
  F --> J[Price evidence: auto checked, pending or held]
```

| Control / job | Responsibility and caution |
| --- | --- |
| Find and prepare new listings | Starts the guarded new-listing workflow; its scope and switches must be checked. The development pilot is capped; an England-wide release scan can be resource intensive. |
| Overture feed / scheduled release check | Discovers a release and scans the relevant records. Scheduled feed jobs are conditional on feed and scheduled-task settings. |
| Candidate assessment / enrichment | Checks candidate category, geography, website and conflicts. A successful website response alone does not establish branch identity. |
| Publication sweep | Reassesses eligible candidates and publishes only when gates pass. It can run independently of the feed; `OVERTURE_AUTO_PUBLISH` is a separate switch. |
| Council identity checks | Bounded check of held places using official council pages. Matched evidence can permit a new publication decision; unsuccessful discovery is not a negative verdict. |
| Price enrichment / retry / reprocess | Retrieves permitted provider evidence and creates price rows. Retry and reprocess have different scopes; verify the selected count and terminal outcomes. |
| Review queues / archive | Publication and enrichment queues are separate. Candidate and price archive/restore actions retain reasons and audit; archiving is not publication, rejection or deletion. |
| Duplicate link | Reviewer-confirmed link to a canonical candidate; does not delete source records. It is not a substitute for full automated consolidation. |
| Recovery / watchdog | Stalled-run and stale-run jobs can affect active processing. Review the exact feature switches and run state before enabling. |

Celery uses `Europe/London`. With configured scheduled tasks enabled, the current code defines a daily release check and retry/recovery jobs; the watchdog and publication sweep have their own flags. Inspect `celery_app.py`, the admin status endpoint and actual environment before assuming any task is enabled. Never run two independent Beat schedulers for the same queue.

## 6. Local development, checks and release discipline

1. Clone GitHub `main` and read the repository documentation and `.env.example`. Do not copy secrets into a commit. Confirm which Docker Compose file and database the team is using; local preview ports can coexist with another Everguide stack.
2. Use the documented local setup in [README](../README.md) and [Render preparation](../RENDER_DEPLOYMENT.md). The fresh-preview helper and compose file depend on an explicitly provided database URL, reviewer credentials and, in the previous laptop environment, a local trust bundle. They are not portable production configuration as-is.
3. Run relevant API tests and frontend lint/type/build checks for each change. The last full API run before commit `2c9236a` reported **404 passed, 2 skipped**, with a Starlette deprecation warning. That is historical evidence, not acceptance of subsequent changes.
4. Apply Alembic migrations to a disposable or backed-up environment and verify revision and PostGIS. The repository contains historical migration `0013_companies_house_reset.py`, which is destructive; do not apply a fresh chain blindly to a populated database.
5. Test a bounded pilot and compare source records, holds, published records, prices, review actions and audit trail. Keep a timestamped before/after report and inspect representative false positives and false negatives.
6. Review diffs and secrets, commit, push and deploy through the receiving team's reviewed workflow. The previous local working copy used a local checkout as `origin`; use the actual GitHub URL or establish a correctly configured remote rather than relying on that laptop-specific arrangement.

The explicit earlier permission to wipe the developer's isolated preview **does not authorise** resetting staging or production. Never replace a hosted database with a laptop copy after business registrations or other live changes exist.

## 7. Render public-launch plan

**Current state:** `render.yaml` and [Render deployment preparation](../RENDER_DEPLOYMENT.md) are a starting design. They have not been validated as a deployed Render environment. Decide who owns the Render workspace, billing, domain/DNS, security, operations and support before provisioning. Review current Render plans and prices directly; the Blueprint specifies paid resources and staging plus production will have separate costs.

### Proposed service topology

| Component | Proposed Render resource | Critical considerations |
| --- | --- | --- |
| Public web | Docker web service | Build-time public API URL and indexing setting; domain, TLS and SEO. |
| API | Docker web service | `/health/ready`, explicit CORS, reviewer and business authentication; review public API exposure. |
| Processing | Background worker | Start with bounded concurrency; measure memory, CPU, duration and external request load. |
| Scheduling | One background worker running Celery Beat | One scheduler only; job and publication switches off until deliberately enabled. |
| Data | Managed Render Postgres with PostGIS | Private network, migration/backup/restore and region requirements. |
| Queue and rate-limit store | Render Key Value | Private access, appropriate capacity, persistence and eviction policy. |

Render supports Docker services and private networking, and PostGIS is a supported Render Postgres extension; validate extension permissions and the exact selected plan in staging. Render's documentation describes [Docker deployments](https://render.com/docs/docker), [Blueprint configuration](https://render.com/docs/blueprint-spec), [Postgres extensions](https://render.com/docs/postgresql-extensions), [Key Value persistence](https://render.com/docs/key-value) and [custom domains](https://render.com/docs/custom-domains). The current Blueprint uses Frankfurt; confirm data residency, availability, latency and current service/plan choices with the owner.

### Staging → production sequence

1. **Review and provision separate staging.** Adapt Blueprint names, cost/region and environment settings. Restrict access to staging as well as disabling search indexing. Create separate staging database, queue, credentials and domain/origins. Protect administrative routes and provider data.
2. **Build images with the right values.** `NEXT_PUBLIC_API_BASE_URL` and `WAYLANTA_SEARCH_INDEXING` are build-time settings; rebuild when changing them. Configure server-side `DIRECTORY_INTERNAL_API_URL`, explicit `CORS_ALLOWED_ORIGINS`, reviewer credential hashes and other required secrets. Validate that API and frontend are reachable in the chosen topology.
3. **Validate database and queue.** Test PostGIS and the Alembic path on a disposable staging database. The Blueprint proposes a paid API pre-deploy migration; coordinate worker/scheduler starts so schema migrations complete first. Test backup and restore and Redis/Key Value persistence, limits and job recovery. Verify the default logical database/queue arrangement before enabling background work.
4. **Exercise staging with jobs disabled.** Validate health, security, admin access, business claims/registration/recovery, search, pricing, source attribution, error handling, accessibility and monitoring. Run bounded tests with non-sensitive or appropriately protected data. Test rollback and a restore, not just backup creation.
5. **Resolve the data cutover plan.** The Git repository is not a listing database. Decide whether to seed a fresh production database or perform a controlled, approved initial migration. Account for privacy and changes after a backup. Once production contains provider accounts, claims or decisions, never overwrite it with a laptop copy.
6. **Review before public traffic.** Resolve data quality and classification exceptions, especially the pilot cases in section 4. Confirm legal/editorial review, privacy notices, accessibility, security, operations, incident ownership and commercial disclosures. Approve the final architecture and costs.
7. **Launch `waylanta.co.uk`.** Configure the domain and HTTPS in Render, verify DNS and the intended production build, enable indexing only for the approved public environment, submit sitemap / verify Search Console, and smoke-test representative pages and searches. Render's default service hostname also needs an explicit canonical and access strategy.
8. **Enable processing deliberately.** Turn on only the required scheduler, enrichment and publication settings after data and operational checks. Monitor service health, queues, failed tasks, exceptions, publication changes, database usage and spending; retain a rollback/restore plan and named on-call owner.

Do not assume `robots.txt` alone protects staging, that a successful build proves the Blueprint works, or that an HTTP 200 establishes directory correctness.

### Laptop processing and hosted data

The desired lower-cost operating model runs discovery and processing for **new** Overture listings on the laptop, leaving existing hosted listings and business data untouched. The repository has a guarded preview and opt-in draft handoff with destination rechecks, but hosted-to-laptop job initiation, end-to-end staging validation, complete admin progress and production cutover/publication are not complete. Handoff creates drafts rather than directly publishing, and matching cannot guarantee every duplicate is detected. Do not enable it against production until the receiving team validates security, destination concurrency, recovery, idempotency, data provenance and rechecks.

## 8. Priority handover milestones

| Order | Milestone | Exit evidence |
| --- | --- | --- |
| 1 | Reproducible local environment and ownership | Team can run tests, identify the target DB and revision, access the repo and distinguish local, staging and production credentials. |
| 2 | Candidate identity, corrections and duplicates | Evidence-backed field corrections, branch handling and canonical linking work end to end with audits, source lineage, conflict tests and no unintended changes to existing listings. |
| 3 | Reprocess and validate pilot | Deploy tested code locally, reprocess eligible candidates, compare before/after counts and inspect samples including published false positives. |
| 4 | Price and provider validation | Measure representative HTML/PDF precision and service mapping; complete a consenting business cohort covering claims, registration, updates and recovery. |
| 5 | Render staging | Separate protected staging successfully builds, migrates, restores, runs bounded workflows and passes security, accessibility and performance checks. |
| 6 | Production launch | Named owners approve data, privacy, domain, monitoring, recovery, costs and operational support; release to `waylanta.co.uk` with tested rollback. |
| 7 | Coverage and sustainability | Expand categories and geography on evidence; test optional provider features before paid plans or promotion. |

## 9. Access and operational handover checklist

The sending and receiving teams should agree owners and transfer access securely for: GitHub repository and branch protections; Render workspace and billing; domain registrar and DNS; production/staging secret stores; reviewer credential lifecycle; database and backup administration; provider verification and recovery; privacy/data requests; monitoring and incident response; editorial review and Search Console. Record named owners and escalation contacts in the receiving organisation's protected system—not in this public repository.

Before acceptance, the receiving team should independently reproduce a local setup, inspect the working deployment and data state, run the chosen tests, restore a backup in isolation, review open exceptions and agree a production launch decision. Current documentation does not certify production readiness.
