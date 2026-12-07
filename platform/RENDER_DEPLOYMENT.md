# Preparing Waylanta for Render

This is a deployment preparation guide, not a provisioned or validated production deployment. Keep the existing local Docker Compose environment for development. Create separate Render resources and credentials for staging and production; never point a preview at the live database.

## Service layout

- A web service built from `apps/web/Dockerfile`.
- An API service built from `apps/api/Dockerfile`, with a health check at `/health/ready`.
- A Celery worker and exactly one Celery Beat scheduler, built from the API image. Keep scheduled import, enrichment and publication switches disabled until the migration and checks are complete. Size the import worker based on measured memory usage; the local concurrency of eight is not a safe default for a small cloud instance.
- Managed PostgreSQL with PostGIS enabled, and a persistent Redis-compatible queue. Keep both private. Configure the queue to avoid evicting jobs and monitor its capacity.

Use one region for the API, database, queue and workers. Render provides a Frankfurt region but no UK region as of December 2026. Confirm the preferred data location before creating resources.

## Configuration to validate

- Provide the API and workers with `DATABASE_URL` using the `postgresql+psycopg://` SQLAlchemy scheme. Run the database migrations once as a controlled release step, before application traffic is switched over; do not make each worker run migrations at startup.
- Provide `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND` to the services that need them. The existing setup uses logical databases 0, 1 and 2: verify support and persistence on the chosen managed service before enabling jobs.
- If the browser uses a separate API origin, set `CORS_ALLOWED_ORIGINS` to an explicit comma-separated list of allowed website origins. Do not use a wildcard with credentials.
- Build the frontend with `NEXT_PUBLIC_API_BASE_URL` set to the public HTTPS API origin or a correctly configured same-origin proxy. This setting is compiled into browser code; setting it only on the running container is insufficient. Configure `DIRECTORY_INTERNAL_API_URL` for server-rendered directory pages to reach the API.
- Only the production build for the verified permanent domain should set the Docker build argument `WAYLANTA_SEARCH_INDEXING=true`. Staging and previews must remain non-indexable. The production and staging images therefore need environment-appropriate build settings.
- Set reviewer credentials and other sensitive settings using Render's secret management. Never commit credentials or database URLs to the repository.
- Ensure the API listens on Render's assigned `PORT`, with HTTPS and authentication configured for administrative routes. Review any public API exposure, origin rules and provider account flows before launch.

## Release and data migration

1. Test locally and run automated checks for the change. Build and test a separate, non-indexable staging deployment.
2. Create a backup of the existing local database and test restoring it into staging. Run migrations and compare published listing counts, location searches, prices and representative profiles. The Git repository does not contain the current listing database.
3. Verify administrative access, provider onboarding, queue operation and rollback/restore using test accounts and staging data. Keep automated jobs disabled until verified.
4. Prepare production resources and restore the approved data using a planned cutover, accounting for changes made after the backup. Validate before routing the domain.
5. Point the domain to the production service, verify HTTPS, health checks and representative searches, then enable scheduled jobs deliberately. Monitor usage, errors and spending.

The current repository is not yet a complete Render deployment: service definitions, production networking and secret configuration, backup/restore, migration execution and an end-to-end staging test remain to be implemented and verified.
