# Preparing Waylanta for Render

This is a deployment preparation guide, not a provisioned or validated production deployment. The repository-root `render.yaml` defines a staging-first Blueprint with paid resources; review the plan and costs before creating it. Keep the existing local Docker Compose environment for development. Create separate Render resources and credentials for staging and production; never point a preview at the live database.

## Service layout

- A web service built from `apps/web/Dockerfile`.
- An API service built from `apps/api/Dockerfile`, with a health check at `/health/ready`.
- A Celery worker and exactly one Celery Beat scheduler, built from the API image. Keep scheduled import, enrichment and publication switches disabled until the migration and checks are complete. Size the import worker based on measured memory usage; the local concurrency of eight is not a safe default for a small cloud instance.
- Managed PostgreSQL with PostGIS enabled, and a persistent Redis-compatible queue. Keep both private. Configure the queue to avoid evicting jobs and monitor its capacity.

Use one region for the API, database, queue and workers. Render provides a Frankfurt region but no UK region as of December 2026. Confirm the preferred data location before creating resources.

## Configuration to validate

- The Blueprint supplies Render's PostgreSQL connection string to the API and workers; the application normalises it to the `postgresql+psycopg://` SQLAlchemy scheme. The API's paid pre-deploy command runs migrations, including the PostGIS migration, before the new API starts. Run and verify migrations and restoration in staging first; do not make workers run migrations.
- The Blueprint points `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND` at the same persistent Key Value instance and its default logical database. Validate queue isolation, persistence and rate limiting in staging before enabling jobs. Local Compose retains its existing logical databases 0, 1 and 2.
- If the browser uses a separate API origin, set `CORS_ALLOWED_ORIGINS` to an explicit comma-separated list of allowed website origins. Do not use a wildcard with credentials.
- Build the frontend with `NEXT_PUBLIC_API_BASE_URL` set to the public HTTPS API origin or a correctly configured same-origin proxy. This setting is compiled into browser code; setting it only on the running container is insufficient. Configure `DIRECTORY_INTERNAL_API_URL` for server-rendered directory pages to reach the API.
- Only the production build for the verified permanent domain should set the Docker build argument `WAYLANTA_SEARCH_INDEXING=true`. Staging and previews must remain non-indexable. The production and staging images therefore need environment-appropriate build settings.
- Set reviewer credentials and other sensitive settings using Render's secret management. Never commit credentials or database URLs to the repository.
- Ensure the API listens on Render's assigned `PORT`, with HTTPS and authentication configured for administrative routes. Review any public API exposure, origin rules and provider account flows before launch.
- Render supplies service environment variables as Docker build arguments when the Dockerfile declares matching `ARG`s. After changing `NEXT_PUBLIC_API_BASE_URL` or `WAYLANTA_SEARCH_INDEXING`, rebuild the website image; a restart alone is not enough.
- The Blueprint disables automatic deployment and scheduled jobs, including the active-run watchdog. Restore the desired processing and publication settings explicitly in the shared environment group after data migration and verification. The scheduler must run as a single instance.

## Release and data migration

1. Test locally and run automated checks for the change. Build and test a separate, non-indexable staging deployment.
2. Create a backup of the existing local database and test restoring it into staging. Run migrations and compare published listing counts, location searches, prices and representative profiles. The Git repository does not contain the current listing database.
3. Verify administrative access, provider onboarding, queue operation and rollback/restore using test accounts and staging data. Keep automated jobs disabled until verified.
4. Prepare production resources and restore the approved data using a planned cutover, accounting for changes made after the backup. Validate before routing the domain.
5. Point the domain to the production service, verify HTTPS, health checks and representative searches, then enable scheduled jobs deliberately. Monitor usage, errors and spending.

The Blueprint has not yet been validated by Render or deployed. Production networking and secret configuration, backup/restore, migration execution and an end-to-end staging test remain to be verified. Separate staging and production require distinct resources, secrets and public origins; the Blueprint's prompted values and fixed resource names must be adapted for each environment. Confirm staging is access-restricted as well as non-indexable before loading any non-public data.

## Planned local processing: new listings only

The intended cost-saving workflow runs Overture discovery and any checks for newly discovered records on the laptop. Its scope is funeral directors, direct cremation and repatriation specialists, cemeteries, crematoria and natural burial grounds. Candidate evidence must establish the appropriate category; ambiguous records are exceptions. An Overture category's availability and coverage must be checked rather than assumed.

Existing public or unpublished providers, places, branches and candidates must not be refreshed, enriched, reclassified, published, deleted or otherwise modified by this local workflow. An existing Overture identity is always skipped. Before inserting, check for possible matches without an Overture identity using name, address, location and other available evidence; uncertain matches go to exception review, not automatic insertion. Recheck identity and matching against the latest hosted data at transfer time to avoid duplicates created since the laptop's last snapshot. Reprocessing a transfer must be idempotent and never update an existing listing.

Transfer approved new records and their source evidence selectively into the hosted database. Never replace the hosted database with a laptop copy: it can contain provider registrations, claims, account changes and administrative decisions. The transfer process must preserve those records and apply normal category, identity, publication and provenance safeguards. Report new, skipped and exception counts and retain an audit trail. No new listing should be considered verified merely because it has a website.

The general release scan now skips previously imported Overture IDs, filters explicit out-of-scope classes and sends ambiguous categories to review. A guarded local admin action is available only when `NEW_LISTING_WORKFLOW_ENABLED=true`, the feed and enrichment are enabled and related imports are disabled. In this mode automatic publication selects unchecked candidates belonging to completed new-listing runs, including candidates whose only hold is an unavailable website; every selected record still goes through the independent publication checks. Configure the same settings for the API, scheduler and workers; the flag does not establish a secure connection from a hosted portal to a laptop. The new database is `waylanta_fresh_20261207` in the existing local Postgres instance; the existing application remains connected to its original database.

The authenticated `/api/v1/overture/handoff/preview` endpoint now offers read-only destination screening. The local `python -m app.handoff_preview_client --run-id <id>` command sends minimal identifying fields for a completed local run to an HTTPS destination using `WAYLANTA_DESTINATION_URL` and `WAYLANTA_REVIEWER_TOKEN` environment variables. It does not follow redirects and does not write or publish records. Its results are a point-in-time preview, not a reservation or approval; they cannot replace a recheck at the final write boundary.

The local client also supports `--run-id <id> --transfer` for completed new-listing scans. This is an opt-in, one-record-at-a-time draft transfer; destination access is disabled by default and requires `NEW_LISTING_HANDOFF_ENABLED=true`, reviewer authentication and automatic publication disabled. Before each insert the destination locks the relevant PostgreSQL tables, rechecks candidate IDs, registered branches and pending registrations, and either inserts a new draft or holds/skips the record. Source lineage is retained; transferred price rows are pending review and carry source URLs, dates and rights text, but local database permission IDs and review decisions are not reused. Repeating a transfer skips IDs already present. No existing provider, branch, account or claim is updated, and the transfer never publishes.

Hosted-to-laptop job initiation, end-to-end staging validation, full transfer progress in the admin portal and a production publication/cutover process are **not yet implemented**. The current preview and matching rules cannot guarantee all possible duplicates are detected. The existing related-service pilot is Thurrock-specific, and other existing processing commands must not be assumed to satisfy the new-only restrictions. Do not enable handoff or run it against production until the remaining safeguards are implemented and tested. Overture-only discovery may not provide comprehensive repatriation coverage; registration remains available.
