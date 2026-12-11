# Waylanta development handover

**Reviewed 11 December 2026.** The maintained source is `platform/`. The implementation baseline was pushed to GitHub `main` in commit `2c9236a`; documentation may have subsequent working-tree edits; `release_v2.8.0/` is a historical packaged snapshot. Do not equate source presence with deployment or a released version.

## Start here

- [Detailed engineering and operations handover](TEAM-HANDOVER.md)

- [Technical requirements, observed pilot and milestones](TECHNICAL-REQUIREMENTS.md)
- [Product requirements](PRODUCT-REQUIREMENTS.md)
- [Workflow diagrams](WORKFLOWS.md)
- [Consolidated release history](../CHANGELOG.md)
- [Repository file catalogue](REPOSITORY-FILES.md)
- [Render and local processing notes](../RENDER_DEPLOYMENT.md)

The portal supports UK bereavement guidance, browser-local checklist progress, directory search and comparison, and a separate business registration/claim process. The active automated import policy covers Overture funeral directors, direct cremation, repatriation and funeral places; other service categories are registration or claim-led. Classification and coverage are not complete, and publication remains separately guarded.

## Current delivery position

The local pilot in `waylanta_fresh_20261207` contains 48 candidates: 26 published and 22 unpublished at the time of the 11 December review. This is a bounded development sample, not national coverage. Automatic publication, enrichment and price visibility depend on target runtime switches. The repository includes schema migrations through `0029_price_review_archives`; the inspected local preview was at that revision. Other databases must be checked independently.

The immediate unfinished work is to integrate evidence-backed field corrections into assessment and publication while retaining original Overture values; safely reconcile duplicate GERS records; improve branch-specific identity and address checks; deploy and reprocess eligible candidates; and inspect published as well as held results. The East Hill/London Road Lilley candidates expose both a classification conflict and an address-verification risk. See the technical milestone table for the full acceptance criteria.

## Operating boundaries

The stack uses Next.js, FastAPI, Celery, Redis and PostgreSQL/PostGIS. Reviewer bearer credentials and business accounts have distinct roles; provider access is branch-scoped. Business registrations, account recovery and price changes need appropriate verification and auditing. Recovery delivery is currently manual.

Never replace a hosted database with a laptop database: hosted user registrations, claims and decisions may be lost. The explicit permission previously given to wipe the isolated development preview does not authorise wiping any other environment. Historical migration `0013_companies_house_reset.py` is destructive; check the actual revision and verify backup/restore before changing a persistent database. Production hosting, security, accessibility, operational monitoring, retention and backup testing are outstanding.

The archived, time-specific handover is retained under `docs/history/`; other dated analysis files are historical evidence, not live counts.
