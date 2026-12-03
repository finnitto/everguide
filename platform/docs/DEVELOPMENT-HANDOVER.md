# Waylanta development handover

**Snapshot:** 3 December 2026, application commit `cce39a2` on GitHub `main`. The maintained application is in `platform/`; the `release_v2.8.0/` directory is a historical snapshot. The prior 18 November handover is preserved in [history](history/DEVELOPMENT-HANDOVER-2026-11-18.md). Its branch, run counts, switches, publication policy and test results are historical, not current operational facts.

## Start here

- [Technical and product requirements, next steps and milestones](TECHNICAL-REQUIREMENTS.md)
- [Implemented workflow diagrams](WORKFLOWS.md)
- [Consolidated release notes](RELEASE-NOTES-CONSOLIDATED.md)
- [Business account verification and recovery operations](BUSINESS-ACCOUNT-OPERATIONS.md)
- [Implementation roadmap](IMPLEMENTATION-ROADMAP.md)
- [Reviewer credential operations](REVIEWER-CREDENTIAL-OPERATIONS.md)

## Current product and data model

Waylanta supports families with practical bereavement guidance, an optional browser-local checklist, grief support, and an England-focused public funeral-director directory with search, map, price information and comparison. Current public guidance is UK-oriented but some legal processes differ between nations. Editorial review remains necessary.

Overture is the sole automated funeral-director import source. Candidate data retains source lineage; Companies House is not used in the current Overture assessment or enrichment path. Candidate assessment, enrichment approval, price evidence and publication are separate decisions. Eligible Overture publication is guarded by configuration; assess the actual environment rather than inferring the switch from the code or an old screenshot.

Verified business registration is an additional, distinct source of listings; it does not require an Overture record. A reviewer checks authority before granting branch-scoped access. For new businesses, verification creates a draft. A separate reviewer action publishes supported England funeral-director drafts after postcode validation. Other categories can register as drafts but are not yet served in the public directory. Provider-entered contact details can update a granted branch; price submissions are reviewed before publication. Business claims and price review do not imply an independent inspection or recommendation.

HTML and text-based PDF prices are parsed deterministically; no OpenAI key is required. The narrow automatic price policy, unverified extraction labels, manual review and price freshness are distinct. Source evidence, package scope and third-party-fee caveats matter; not finding a price does not mean none exists. Scanned PDFs are not currently OCR'd.

## Stack, configuration and operations

- `apps/web`: Next.js public portal, business pages and reviewer portal. `NEXT_PUBLIC_API_BASE_URL` defaults to `http://localhost:8000`.
- `apps/api`: FastAPI, SQLAlchemy, migrations and Celery jobs. PostgreSQL/PostGIS stores directory, evidence, business access and audit records; Redis supports tasks and intake rate limiting.
- Relevant settings: `OVERTURE_AUTO_PUBLISH` defaults false, `OVERTURE_AUTO_PROCESS` and `OVERTURE_FEED_ENABLED` default true, `OVERTURE_SCHEDULED_TASKS_ENABLED` defaults false, `PRICE_ENRICHMENT_ENABLED` defaults true, and `WEBSITE_MAX_REDIRECTS` defaults to 3 with a maximum of 5. Environment values can override these; check the running API/admin status before acting.
- Reviewer credentials are configured by hash through `IDENTITY_REVIEW_CREDENTIALS`; no credential means reviewer access fails closed. Business accounts have separate password/session authentication and branch grants. The current API CORS allowlist is local-only and requires deployment-specific work for a hosted environment.
- Account recovery is manual: a reviewer independently verifies the account holder, issues a single-use 30-minute code and shares it through a secure channel. There is no configured automated email service. See the operations guide above.

## Database and validation

Application migrations reach `0027_business_recovery`; `0025`–`0027` add the provider-access foundation. The previous local deployment was verified at that revision and the provider pages and readiness endpoint returned HTTP 200. The migrations were also exercised on a disposable PostgreSQL database. Do not treat that observation as the state of another environment or a future runtime.

Eighteen focused API tests covering the provider workflow, public directory and reviewer authentication passed before local deployment. The production web build passed with an existing autoprefixer warning; an isolated PostgreSQL/Redis test exercised registration, publication, price replacement and recovery. These results do not establish production security, accessibility, or content acceptance. Run the relevant checks again for the actual change and target environment.

Never apply historical destructive migration `0013_ch_reset` to a populated database. Check the existing Alembic revision and take and test a restorable backup before migrating persistent data. Do not remove the active database volume. Production hosting, secrets, access controls, retention, monitoring and backup/restore remain open; local deployment and a GitHub push are not production sign-off.

## Open work

The current prioritised proposals and exit criteria are in [Technical requirements](TECHNICAL-REQUIREMENTS.md#proposed-milestones-and-exit-criteria). Immediate priorities are an end-to-end provider pilot and security/accessibility review; reliable account and recovery operations; clearer price replacement and extraction coverage; and category-specific work before offering a wider public local-services directory. Commercial features are proposals, not implemented products.
