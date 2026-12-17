# Preparing Waylanta for Render

The repository-root `render.yaml` defines four paid resources for staging. Use separate resources and credentials for production. Keep England-wide discovery, import and enrichment on the laptop with the local Docker Compose stack.

## Base staging and monthly cost

| Resource | Plan | Monthly base |
| --- | --- | ---: |
| Next.js web | `0.5c-512mb` | $7 |
| FastAPI | `0.5c-512mb` | $7 |
| Private PostgreSQL with PostGIS | `0.5c-1g` | $19 |
| Private persistent Key Value | `256mb` | $10 |
| **Total** | | **$43** |

Estimates are in USD before storage, bandwidth, tax and any workspace charges. Confirm rates before provisioning. Key Value uses `noeviction` and journal/snapshot persistence. The Blueprint has no standing Celery worker or scheduler. Check the service list and billing separately if a previously provisioned staging environment includes either service. [Render pricing](https://render.com/pricing)

Keep the services in one region. The Blueprint uses Frankfurt. Set staging access restrictions and verify the data location before loading non-public data.

## Configuration to validate

- The Blueprint supplies Render's PostgreSQL connection string to the API; the application normalises it to the `postgresql+psycopg://` SQLAlchemy scheme. The API's paid pre-deploy command runs migrations, including the PostGIS migration, before the new API starts. Run and verify migrations and restoration in staging first; do not make workers run migrations.
- The Blueprint points `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND` at the same persistent Key Value instance and its default logical database. Validate queue isolation, persistence and rate limiting in staging before enabling jobs. Local Compose retains its existing logical databases 0, 1 and 2.
- If the browser uses a separate API origin, set `CORS_ALLOWED_ORIGINS` to an explicit comma-separated list of allowed website origins. Do not use a wildcard with credentials.
- Build the frontend with `NEXT_PUBLIC_API_BASE_URL` set to the public HTTPS API origin or a correctly configured same-origin proxy. This setting is compiled into browser code; setting it only on the running container is insufficient. Configure `DIRECTORY_INTERNAL_API_URL` for server-rendered directory pages to reach the API.
- Only the production build for the verified permanent domain should set the Docker build argument `WAYLANTA_SEARCH_INDEXING=true`. Staging and previews must remain non-indexable. The production and staging images therefore need environment-appropriate build settings.
- Set reviewer credentials and other sensitive settings using Render's secret management. Never commit credentials or database URLs to the repository.
- If a hosted API cannot parse the reviewer JSON, set `IDENTITY_REVIEW_CREDENTIALS_B64` to the Base64 encoding of the UTF-8 JSON map of reviewer IDs to SHA-256 token hashes. The encoded setting takes precedence when present. Base64 preserves the JSON characters and does not encrypt the hashes.
- For local Render administration on Windows, store the staging-scoped API key as `RENDER_API_KEY` in `%LOCALAPPDATA%\Waylanta\.env.render.local`. Keep this file outside the checkout and OneDrive. Load the key only into the process that calls Render and keep it out of command output, application configuration and Git.
- Ensure the API listens on Render's assigned `PORT`, with HTTPS and authentication configured for administrative routes. Review any public API exposure, origin rules and provider account flows before launch.
- Render supplies service environment variables as Docker build arguments when the Dockerfile declares matching `ARG`s. After changing `NEXT_PUBLIC_API_BASE_URL` or `WAYLANTA_SEARCH_INDEXING`, rebuild the website image; a restart alone is not enough.
- The Blueprint disables automatic deploys, discovery, enrichment, publication, the watchdog and draft handoff. Keep the processing flags disabled in base staging. Enable draft handoff only for a protected, explicit transfer test.

## Release and data migration

1. Test locally and run automated checks for the change. Build and test a separate, non-indexable staging deployment.
2. Create a backup of the existing local database and test restoring it into staging. Run migrations and compare published listing counts, location searches, prices and representative profiles. The Git repository does not contain the current listing database.
3. Verify administrative access, provider onboarding, queue operation and rollback/restore using test accounts and staging data. Keep automated jobs disabled until verified.
4. Prepare production resources and restore the approved data using a planned cutover, accounting for changes made after the backup. Validate before routing the domain.
5. Point the domain to the production service, verify HTTPS, health checks and representative searches, then monitor usage, errors and spending.

The Blueprint has not yet been validated by Render or deployed. Production networking and secret configuration, backup/restore, migration execution and an end-to-end staging test remain to be verified. Separate staging and production require distinct resources, secrets and public origins; the Blueprint's prompted values and fixed resource names must be adapted for each environment. Confirm staging is access-restricted as well as non-indexable before loading any non-public data.

## Staging workflow verification

1. Deploy the API and confirm that its pre-deploy migration finished. Check `alembic current` against the deployed revision's `alembic heads`, verify PostGIS with `SELECT PostGIS_Full_Version()`, and confirm `/health/ready` returns HTTP 200. Deploy the web service and verify directory search and reviewer access.
2. For a queue smoke test, use a [Render one-off job](https://render.com/docs/one-off-jobs) based on the staging API image. Start Celery with `celery -A app.celery_app:celery_app worker --loglevel=INFO --concurrency=1 -Q staging-smoke`. From a staging shell, send `everguide.system.ping` to `staging-smoke` using `celery_app.send_task("everguide.system.ping", queue="staging-smoke")` and confirm its result. Cancel the temporary job when done. It is billed while running.
3. Use a disposable staging dataset for checks that write records. Match the worker revision and configuration to the API and verify the queue drains and run records reach their expected terminal states. For a test specifically covering scheduled recovery or publication, run exactly one temporary Beat process with only the intended schedule enabled. End temporary compute after validation and restore the base staging flags.

## Scaling as concurrent usage grows

Start with one web instance and one API instance. Load-test postcode and radius searches, map browsing and profile views with representative data. Record request rate, p95 latency, errors, API and web CPU and memory, and database connections and slow queries. Use the same workload at each concurrency step so results are comparable.

| Observation | First scaling action |
| --- | --- |
| Web rendering saturates while the API remains healthy | Increase web instance capacity or add a web replica. Check cache behaviour after the change. |
| API CPU or memory saturates while Postgres has spare capacity | Increase the API plan or add an API replica. Check total database connections across replicas. |
| Radius search slows and Postgres shows query or I/O pressure | Inspect query plans and indexes first, then resize Postgres if needed. Measure again before adding API capacity. |
| Sustained traffic bursts require automatic scaling | Start with manual replicas and measure them. Render autoscaling requires a Pro workspace or higher. Set a replica ceiling and check database connection limits before enabling it. |

Track spend and rerun the same load test after each change. [Render service scaling](https://render.com/docs/scaling)

## Optional directory jobs on Render

Sync the staging Blueprint to provision the `waylanta-directory` Workflow and register `directory_small` and `directory_england` in Frankfurt. In the staging API service, set `RENDER_WORKFLOW_SLUG` to the prefix before `/directory_small` shown in the Workflow dashboard and set `RENDER_WORKFLOW_RUN_KEY` to a staging-scoped Render key with only **Run workflow tasks** set to **Run**. Store the token only on the API service. The API submits a registered task with the directory run ID. The task writes timestamps and outcomes to staging Postgres, which lets Run history work without Workflow read permission.

Select a job and scope explicitly. **Small batch** caps candidate checks at five, limits the Overture import to five pilot records, and limits council discovery to one authority. England-wide runs use separate temporary compute with more memory. The runner exits when the selected work finishes. The public API does not perform the discovery or enrichment, and neither a standing worker nor a schedule is required. Run history records the Render execution and the outcome of each step.

## Laptop processing and draft handoff

Run England-wide Overture imports, council discovery and enrichment on the laptop. The local new-listing workflow checks newly discovered records. Its scope is funeral directors, direct cremation and repatriation specialists, cemeteries, crematoria and natural burial grounds. Candidate evidence must establish the appropriate category; ambiguous records are exceptions. An Overture category's availability and coverage must be checked rather than assumed.

Existing public or unpublished providers, places, branches and candidates must not be refreshed, enriched, reclassified, published, deleted or otherwise modified by this local workflow. An existing Overture identity is always skipped. Before inserting, check for possible matches without an Overture identity using name, address, location and other available evidence; uncertain matches go to exception review, not automatic insertion. Recheck identity and matching against the latest hosted data at transfer time to avoid duplicates created since the laptop's last snapshot. Reprocessing a transfer must be idempotent and never update an existing listing.

Transfer approved new records and their source evidence selectively into the hosted database. Never replace the hosted database with a laptop copy: it can contain provider registrations, claims, account changes and administrative decisions. The transfer process must preserve those records and apply normal category, identity, publication and provenance safeguards. Report new, skipped and exception counts and retain an audit trail. No new listing should be considered verified merely because it has a website.

The general release scan now skips previously imported Overture IDs, filters explicit out-of-scope classes and sends ambiguous categories to review. A guarded local admin action is available only when `NEW_LISTING_WORKFLOW_ENABLED=true`, the feed and enrichment are enabled and related imports are disabled. In this mode automatic publication selects unchecked candidates belonging to completed new-listing runs, including candidates whose only hold is an unavailable website; every selected record still goes through the independent publication checks. Configure the same settings for the API, scheduler and workers; the flag does not establish a secure connection from a hosted portal to a laptop. Verify the active local database and migration before starting a job.

The authenticated `/api/v1/overture/handoff/preview` endpoint now offers read-only destination screening. The local `python -m app.handoff_preview_client --run-id <id>` command sends minimal identifying fields for a completed local run to an HTTPS destination using `WAYLANTA_DESTINATION_URL` and `WAYLANTA_REVIEWER_TOKEN` environment variables. It does not follow redirects and does not write or publish records. Its results are a point-in-time preview, not a reservation or approval; they cannot replace a recheck at the final write boundary.

The local client also supports `--run-id <id> --transfer` for completed new-listing scans. This is an opt-in, one-record-at-a-time draft transfer; destination access is disabled by default and requires `NEW_LISTING_HANDOFF_ENABLED=true`, reviewer authentication and automatic publication disabled. Before each insert the destination locks the relevant PostgreSQL tables, rechecks candidate IDs, registered branches and pending registrations, and either inserts a new draft or holds/skips the record. Source lineage is retained; transferred price rows are pending review and carry source URLs, dates and rights text, but local database permission IDs and review decisions are not reused. Repeating a transfer skips IDs already present. No existing provider, branch, account or claim is updated, and the transfer never publishes.

### JSONL export and replay

From `platform/apps/api` with the laptop database configured, export a small batch into a new directory:

```text
python -m app.handoff_preview_client --run-id 2 --export-jsonl local-export --limit 3
```

The export contains `manifest.json` with the run ID, release, schema version, count and SHA-256 checksum, plus `listings.jsonl` with one prepared Overture draft payload per line. Use a private directory for exports and reports because they contain provider data and evidence. The manifest records local preparation holds.

Set `WAYLANTA_DESTINATION_URL` to the staging API HTTPS origin and load the staging reviewer token into `WAYLANTA_REVIEWER_TOKEN` for this process. Enable draft handoff on staging for the test, then upload with a new report path for each attempt:

```text
python -m app.handoff_preview_client --upload-jsonl local-export --report transfer-report-1.jsonl
python -m app.handoff_preview_client --upload-jsonl local-export --report transfer-report-2.jsonl
```

The uploader validates the manifest and all records before making requests and flushes each outcome to the report. On interruption, replay the same export with a new report. The destination skips already-inserted identities, including a draft committed before a connection failed. Compare inserted counts and inspect the report's review reasons. Disable staging handoff and redeploy after the test.

An Overture export includes eligible reviewer-approved field corrections. The destination keeps the original source fields, records the reviewer, evidence URL and correction revision, and uses the corrected values to check for conflicts and create the draft. Automatic location repairs still require separate review.

To export the latest accepted council observations for published local venues, use `--council-venues --export-jsonl council-export --limit 3`. Council exports are snapshots of accepted venue evidence. Upload with the same `--upload-jsonl` command. Staging creates private provider and branch drafts with pending council observations. Replaying a council snapshot skips the same venue identities. Possible matches to other branches or pending registrations are held for review.

For a verified council release, add `--publish-council` to `--upload-jsonl` while the staging handoff is enabled. Each record uses the accepted council evidence exported from the laptop. Staging checks its identity and possible duplicates before publishing. The insert and publication commit together, and a repeat upload skips already-published venues. Holds appear in the upload report. Existing council exports can still be uploaded as drafts by omitting the publication option.

For an England-wide Overture draft export, add `--include-laptop-published` to the completed local scan export. This includes both enrichment-approved and laptop auto-published candidates. Preparation holds and destination duplicate checks still apply, and Overture uploads create private drafts. A funeral-director record without a website can use the recorded laptop publication decision when it matches a completed run and publication audit event. The destination rechecks the Overture source licence, identity, address, England scope and duplicate signals. Public listing checks remain a separate step.

For a one-step Overture release, mark the export locally and use the usual upload command:

```shell
python -m app.handoff_preview_client --run-id 2 --export-jsonl verified-overture --publish-verified-overture
python -m app.handoff_preview_client --upload-jsonl verified-overture --report overture-release-report.jsonl
```

The uploader resolves postcode evidence on the laptop before sending anything. Render rechecks the transferred record against current directory identities and the publication rules. A valid laptop publication decision can publish in the same transaction; other records stay private, and exact replays skip existing identities. Global automatic publication and hosted enrichment stay disabled.

Price lines retain amounts, ranges, service and option details, dates and source evidence. Render remaps permissions to its own provider records and retains current approvals only when permissions match. It can derive the same standing first-party permission for an independently verified Overture website. Unmatched source permissions leave price evidence private for review. The upload report includes approved, pending and permission-held price counts.

Completed laptop runs can travel with a listing export by adding `--history-run-id` once per run and `--history-source-id` with a stable UUID for that database. Reuse the same UUID when re-exporting from that database. To transfer history alone, use:

```shell
python -m app.handoff_preview_client --run-history-only --history-run-id 1 --history-run-id 2 --history-run-id 3 --history-source-id <laptop-database-uuid> --export-jsonl laptop-history
python -m app.handoff_preview_client --upload-jsonl laptop-history --report laptop-history-report.jsonl
```

The checksum-verified `run-history.jsonl` sidecar contains timestamps and stored aggregate counts. Render stores a read-only snapshot, shows it under **Laptop processing history** in Run history, and skips an identical replay. Historical publication counts describe the laptop run. Staging publication and draft counts remain available in Directory coverage. The history endpoint uses reviewer authentication and creates no listings or jobs.


Hosted-to-laptop job initiation, end-to-end staging validation, full transfer progress in the admin portal and a production publication/cutover process are **not yet implemented**. The current preview and matching rules cannot guarantee all possible duplicates are detected. The existing related-service pilot is Thurrock-specific, and other existing processing commands must not be assumed to satisfy the new-only restrictions. Do not enable handoff or run it against production until the remaining safeguards are implemented and tested. Overture-only discovery may not provide comprehensive repatriation coverage; registration remains available.
