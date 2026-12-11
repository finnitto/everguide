# Repository file catalogue

Generated 11 December 2026 from Git tracked files and non-ignored untracked files in this working tree. Paths are relative to the repository root and sorted case-insensitively. Files matching Git ignore rules, including tracked files matching those rules, are excluded. The historical `release_v2.8.0/` snapshot is included and labelled; it is not the maintained source tree. Existing local changes are included. Regenerate after repository changes.

**Files listed:** 405.

| Relative path | Purpose |
| --- | --- |
| `.github/workflows/everguide-validation.yml` | YAML configuration for everguide validation. |
| `.harness/orgs/default/projects/default_project/pipelines/pipeline_finnitto_everguide_build_6054.yaml` | YAML configuration for pipeline finnitto everguide build 6054. |
| `analysis-output/authority_counts.py` | Python utility for authority counts. |
| `analysis-output/google-ss6-crematoria-sample.csv` | Saved analysis dataset: google ss6 crematoria sample. |
| `analysis-output/waylanta-authority-comparison.csv` | Saved analysis dataset: waylanta authority comparison. |
| `platform/.dockerignore` | Patterns excluded from the Docker build context. |
| `platform/.env.example` | Example environment settings; template values only. |
| `platform/.gitignore` | Patterns excluded from Git discovery. |
| `platform/.stage1-api-override.yml` | YAML configuration for stage1 api override. |
| `platform/apps/api/.dockerignore` | Patterns excluded from the Docker build context. |
| `platform/apps/api/alembic.ini` | Repository file for alembic ini. |
| `platform/apps/api/app/__init__.py` | Initialises the Python application package. |
| `platform/apps/api/app/approval_policy.py` | Shared, side-effect-free approval gates used by every discovery adapter. |
| `platform/apps/api/app/candidate_quality.py` | Conservative service classification and candidate-quality helpers. |
| `platform/apps/api/app/celery_app.py` | Python application module for celery app. |
| `platform/apps/api/app/companies_house.py` | Python application module for companies house. |
| `platform/apps/api/app/company_classification.py` | Conservative, explainable triage for Companies House SIC 96030 candidates. |
| `platform/apps/api/app/config.py` | Python application module for config. |
| `platform/apps/api/app/council_cemetery_evidence.py` | Extracts council-operated cemetery entries and addresses from official pages and regulations. |
| `platform/apps/api/app/database.py` | Python application module for database. |
| `platform/apps/api/app/handoff_preview_client.py` | Screen or transfer drafts from a completed local new-listing run. |
| `platform/apps/api/app/identity_assessment.py` | Idempotent, review-only identity and branch assessment helpers. |
| `platform/apps/api/app/identity_review_auth.py` | Authentication for the provenance and identity-review API. |
| `platform/apps/api/app/identity_rules.py` | Pure identity classification and retained-evidence assessment rules. |
| `platform/apps/api/app/identity_tasks.py` | Chunked, resumable Overture-provenance-scoped identity assessment. |
| `platform/apps/api/app/main.py` | Python application module for main. |
| `platform/apps/api/app/matching.py` | Conservative matching helpers for provider and source-observation review. |
| `platform/apps/api/app/models.py` | Python application module for models. |
| `platform/apps/api/app/new_listing_handoff.py` | Conservative new-listing destination checks and draft-only insertion. |
| `platform/apps/api/app/overture_approval.py` | Overture-first approval policy for Everguide funeral-director locations. |
| `platform/apps/api/app/overture_classification_audit.py` | Read-only comparison of stored Overture classifications with current rules. |
| `platform/apps/api/app/overture_corrections.py` | Applies approved field corrections to a copy of an Overture source record. |
| `platform/apps/api/app/overture_feed.py` | Scheduled England-wide ingestion of the latest Overture Places release. |
| `platform/apps/api/app/overture_feed.py.bak` | Historical temporary or backup copy of overture feed py bak; not the active file. |
| `platform/apps/api/app/overture_feed.py.pre-taxonomy-fix.bak` | Historical temporary or backup copy of overture feed py pre taxonomy fix bak; not the active file. |
| `platform/apps/api/app/overture_location_review.py` | Verifies official place-location evidence, checks for duplicates and queues reassessment. |
| `platform/apps/api/app/overture_publication.py` | Conservative, side-effect-free checks for publishing Overture drafts. |
| `platform/apps/api/app/overture_tasks.py` | Persist and process Overture Places observations through the evidence-led pipeline. |
| `platform/apps/api/app/place_identity_discovery.py` | Bounded council-site discovery for Overture burial-place exceptions. |
| `platform/apps/api/app/price_quality_audit.py` | Read-only aggregate quality report for stored price evidence. |
| `platform/apps/api/app/pricing_enrichment.py` | Deterministic price extraction for verified Overture provider candidates. |
| `platform/apps/api/app/provider_approval.py` | Deterministic high-confidence provider auto-approval rules. |
| `platform/apps/api/app/related_service_import.py` | Bounded Overture related-service pilot. |
| `platform/apps/api/app/related_service_pilot.py` | Read-only Overture place-lead coverage pilot; no candidates are imported. |
| `platform/apps/api/app/related_service_recheck.py` | Recheck first-party related-service structured evidence, without publication. |
| `platform/apps/api/app/routers/__init__.py` | Initialises the API router package. |
| `platform/apps/api/app/routers/companies_house.py` | FastAPI endpoints for companies house. |
| `platform/apps/api/app/routers/company_websites.py` | FastAPI endpoints for company websites. |
| `platform/apps/api/app/routers/discovery.py` | FastAPI endpoints for discovery. |
| `platform/apps/api/app/routers/enrichment.py` | FastAPI endpoints for enrichment. |
| `platform/apps/api/app/routers/evidence.py` | FastAPI endpoints for evidence. |
| `platform/apps/api/app/routers/identity_review.py` | FastAPI endpoints for identity review. |
| `platform/apps/api/app/routers/overture.py` | FastAPI endpoints for overture. |
| `platform/apps/api/app/routers/provider_access.py` | FastAPI endpoints for provider access. |
| `platform/apps/api/app/routers/providers.py` | FastAPI endpoints for providers. |
| `platform/apps/api/app/routers/website_discovery.py` | FastAPI endpoints for website discovery. |
| `platform/apps/api/app/schemas.py` | Python application module for schemas. |
| `platform/apps/api/app/search_providers.py` | Provider-independent web search adapters for Everguide. |
| `platform/apps/api/app/service_categories.py` | Public service categories kept separate from funeral-director search. |
| `platform/apps/api/app/tasks.py` | Python application module for tasks. |
| `platform/apps/api/app/website_checks.py` | Conservative checks for independently discovered website candidates. |
| `platform/apps/api/Dockerfile` | Container build instructions for dockerfile. |
| `platform/apps/api/migrations/env.py` | Python utility for env. |
| `platform/apps/api/migrations/script.py.mako` | Repository file for script py mako. |
| `platform/apps/api/migrations/versions/0001_enable_postgis.py` | Alembic database migration for enable postgis. |
| `platform/apps/api/migrations/versions/0002_core_directory.py` | Alembic database migration for core directory. |
| `platform/apps/api/migrations/versions/0003_discovery_runs.py` | Alembic database migration for discovery runs. |
| `platform/apps/api/migrations/versions/0004_source_permissions.py` | Alembic database migration for source permissions. |
| `platform/apps/api/migrations/versions/0005_website_discovery.py` | Alembic database migration for website discovery. |
| `platform/apps/api/migrations/versions/0006_website_verification.py` | Alembic database migration for website verification. |
| `platform/apps/api/migrations/versions/0007_verification_run_tracking.py` | Alembic database migration for verification run tracking. |
| `platform/apps/api/migrations/versions/0008_auto_provider_approval.py` | Alembic database migration for auto provider approval. |
| `platform/apps/api/migrations/versions/0009_expand_website_candidate_status.py` | Alembic database migration for expand website candidate status. |
| `platform/apps/api/migrations/versions/0010_provider_quality_status.py` | Alembic database migration for provider quality status. |
| `platform/apps/api/migrations/versions/0011_provider_quality_actions.py` | Alembic database migration for provider quality actions. |
| `platform/apps/api/migrations/versions/0012_provider_display_name.py` | Alembic database migration for provider display name. |
| `platform/apps/api/migrations/versions/0013_companies_house_reset.py` | Alembic database migration for companies house reset. |
| `platform/apps/api/migrations/versions/0014_candidate_classification.py` | Alembic database migration for candidate classification. |
| `platform/apps/api/migrations/versions/0015_company_profile_enrichment.py` | Alembic database migration for company profile enrichment. |
| `platform/apps/api/migrations/versions/0016_interrupted_enrichment.py` | Alembic database migration for interrupted enrichment. |
| `platform/apps/api/migrations/versions/0017_company_website_discovery.py` | Alembic database migration for company website discovery. |
| `platform/apps/api/migrations/versions/0018_identity_branch_review.py` | Alembic database migration for identity branch review. |
| `platform/apps/api/migrations/versions/0019_identity_assessment_runs.py` | Alembic database migration for identity assessment runs. |
| `platform/apps/api/migrations/versions/0020_overture_production_pipeline.py` | Alembic database migration for overture production pipeline. |
| `platform/apps/api/migrations/versions/0021_overture_company_links.py` | Alembic database migration for overture company links. |
| `platform/apps/api/migrations/versions/0022_branch_overture_provenance.py` | Alembic database migration for branch overture provenance. |
| `platform/apps/api/migrations/versions/0023_stage3_evidence_domains.py` | Alembic database migration for stage3 evidence domains. |
| `platform/apps/api/migrations/versions/0024_pricing_option_groups.py` | Alembic database migration for pricing option groups. |
| `platform/apps/api/migrations/versions/0025_provider_access_requests.py` | Alembic database migration for provider access requests. |
| `platform/apps/api/migrations/versions/0026_business_accounts.py` | Alembic database migration for business accounts. |
| `platform/apps/api/migrations/versions/0027_business_recovery.py` | Alembic database migration for business recovery. |
| `platform/apps/api/migrations/versions/0028_candidate_review_archives.py` | Alembic database migration for candidate review archives. |
| `platform/apps/api/migrations/versions/0029_price_review_archives.py` | Alembic database migration for price review archives. |
| `platform/apps/api/migrations/versions/0030_overture_corrections.py` | Alembic database migration for separate candidate corrections. |
| `platform/apps/api/requirements.txt` | Dependency or text specification for requirements. |
| `platform/apps/api/tests/publication_transaction_check.py` | Integration verification script for publication transaction check. |
| `platform/apps/api/tests/test_auto_approval_extraction.py` | Automated tests for auto approval extraction. |
| `platform/apps/api/tests/test_candidate_quality.py` | Automated tests for candidate quality. |
| `platform/apps/api/tests/test_companies_house_enrichment.py` | Automated tests for companies house enrichment. |
| `platform/apps/api/tests/test_company_classification.py` | Automated tests for company classification. |
| `platform/apps/api/tests/test_directory.py` | Automated tests for directory. |
| `platform/apps/api/tests/test_directory_distance.py` | Automated tests for directory distance. |
| `platform/apps/api/tests/test_discovery.py` | Automated tests for discovery. |
| `platform/apps/api/tests/test_handoff_postgres.py` | Automated tests for handoff postgres. |
| `platform/apps/api/tests/test_health.py` | Automated tests for health. |
| `platform/apps/api/tests/test_identity_assessment_safety.py` | Automated tests for identity assessment safety. |
| `platform/apps/api/tests/test_identity_review.py` | Automated tests for identity review. |
| `platform/apps/api/tests/test_manual_first_schedule.py` | Automated tests for manual first schedule. |
| `platform/apps/api/tests/test_matching.py` | Automated tests for matching. |
| `platform/apps/api/tests/test_migration_revision_length.py` | Automated tests for migration revision length. |
| `platform/apps/api/tests/test_new_listing_handoff.py` | Automated tests for new listing handoff. |
| `platform/apps/api/tests/test_new_only_import.py` | Automated tests for new only import. |
| `platform/apps/api/tests/test_overture_api.py` | Automated tests for overture api. |
| `platform/apps/api/tests/test_overture_approval.py` | Automated tests for overture approval. |
| `platform/apps/api/tests/test_overture_feed.py` | Automated tests for overture feed. |
| `platform/apps/api/tests/test_overture_feed.py.before-fixture-fix` | Historical pre-fix copy of the overture feed py tests. |
| `platform/apps/api/tests/test_overture_identity_links.py` | Automated tests for overture identity links. |
| `platform/apps/api/tests/test_overture_pipeline.py` | Automated tests for overture pipeline. |
| `platform/apps/api/tests/test_overture_pipeline.py.before-in-assertion-fix` | Historical pre-fix copy of the overture pipeline py tests. |
| `platform/apps/api/tests/test_overture_publication.py` | Automated tests for overture publication. |
| `platform/apps/api/tests/test_overture_scheduled_guards.py` | Automated tests for overture scheduled guards. |
| `platform/apps/api/tests/test_overture_v274.py` | Automated tests for overture v274. |
| `platform/apps/api/tests/test_place_identity_discovery.py` | Automated tests for place identity discovery. |
| `platform/apps/api/tests/test_place_price_relevance.py` | Automated tests for place price relevance. |
| `platform/apps/api/tests/test_postcode_county_enrichment.py` | Automated tests for postcode county enrichment. |
| `platform/apps/api/tests/test_price_enrichment.py` | Automated tests for price enrichment. |
| `platform/apps/api/tests/test_pricing_enrichment_queue.py` | Automated tests for pricing enrichment queue. |
| `platform/apps/api/tests/test_pricing_option_groups.py` | Automated tests for pricing option groups. |
| `platform/apps/api/tests/test_provider_access_foundation.py` | Automated tests for provider access foundation. |
| `platform/apps/api/tests/test_provider_approval.py` | Automated tests for provider approval. |
| `platform/apps/api/tests/test_provider_identity_rules.py` | Automated tests for provider identity rules. |
| `platform/apps/api/tests/test_related_service_pilot.py` | Automated tests for related service pilot. |
| `platform/apps/api/tests/test_release_packaging.py` | Automated tests for release packaging. |
| `platform/apps/api/tests/test_render_configuration.py` | Automated tests for render configuration. |
| `platform/apps/api/tests/test_review_archives.py` | Automated tests for review archives. |
| `platform/apps/api/tests/test_shared_approval_policy.py` | Automated tests for shared approval policy. |
| `platform/apps/api/tests/test_stage1_admin_auth.py` | Automated tests for stage1 admin auth. |
| `platform/apps/api/tests/test_stage1_overture_first.py` | Automated tests for stage1 overture first. |
| `platform/apps/api/tests/test_stage3_evidence.py` | Automated tests for stage3 evidence. |
| `platform/apps/api/tests/test_website_checks.py` | Automated tests for website checks. |
| `platform/apps/web/.dockerignore` | Patterns excluded from the Docker build context. |
| `platform/apps/web/app/admin/admin-review.css` | Styles for admin review. |
| `platform/apps/web/app/admin/BusinessRecoveryRequests.tsx` | React component for business recovery requests. |
| `platform/apps/web/app/admin/CandidateCorrection.tsx` | Reviewer form and provenance display for candidate corrections. |
| `platform/apps/web/app/admin/layout.tsx` | Next.js layout and metadata for admin. |
| `platform/apps/web/app/admin/LocationReview.tsx` | React component for location review. |
| `platform/apps/web/app/admin/page.tsx` | Next.js page for the admin route. |
| `platform/apps/web/app/admin/pricing/page.tsx` | Next.js page for the admin/pricing route. |
| `platform/apps/web/app/admin/pricing/pricing-modern.css` | Styles for pricing modern. |
| `platform/apps/web/app/admin/ProviderRequests.tsx` | React component for provider requests. |
| `platform/apps/web/app/admin/ServiceCategorySummary.tsx` | React component for service category summary. |
| `platform/apps/web/app/BrandMark.tsx` | React component for brand mark. |
| `platform/apps/web/app/business/manage/layout.tsx` | Next.js layout and metadata for business/manage. |
| `platform/apps/web/app/business/manage/page.tsx` | Next.js page for the business/manage route. |
| `platform/apps/web/app/business/manage/RecoveryPanel.tsx` | React component for recovery panel. |
| `platform/apps/web/app/business/page.tsx` | Next.js page for the business route. |
| `platform/apps/web/app/business/provider-access.css` | Styles for provider access. |
| `platform/apps/web/app/directory-modern.css` | Styles for directory modern. |
| `platform/apps/web/app/focus-treatment.css` | Styles for focus treatment. |
| `platform/apps/web/app/glass-surface.css` | Styles for glass surface. |
| `platform/apps/web/app/globals.css` | Styles for globals. |
| `platform/apps/web/app/grief-support/page.tsx` | Next.js page for the grief-support route. |
| `platform/apps/web/app/grief-support/support.css` | Styles for support. |
| `platform/apps/web/app/guide/[stage]/page.tsx` | Next.js page for the guide/[stage] route. |
| `platform/apps/web/app/guide/ChecklistReturnLink.tsx` | React component for checklist return link. |
| `platform/apps/web/app/guide/guide.css` | Styles for guide. |
| `platform/apps/web/app/guide/guideRoutes.ts` | Frontend data, routes or metadata for guide routes. |
| `platform/apps/web/app/guide/JourneySection.tsx` | React component for journey section. |
| `platform/apps/web/app/guide/LegacyGuideLinks.tsx` | React component for legacy guide links. |
| `platform/apps/web/app/guide/MovedGuidanceLinks.tsx` | React component for moved guidance links. |
| `platform/apps/web/app/guide/page.tsx` | Next.js page for the guide route. |
| `platform/apps/web/app/guide/PersonalChecklist.tsx` | React component for personal checklist. |
| `platform/apps/web/app/guide/SituationNavigation.tsx` | React component for situation navigation. |
| `platform/apps/web/app/guide/StageContent.tsx` | React component for stage content. |
| `platform/apps/web/app/home-refinement.css` | Styles for home refinement. |
| `platform/apps/web/app/icon.svg` | SVG application icon. |
| `platform/apps/web/app/interaction-feedback.css` | Styles for interaction feedback. |
| `platform/apps/web/app/layout.tsx` | Next.js layout and metadata for the public application. |
| `platform/apps/web/app/locations/[area]/page.tsx` | Next.js page for the locations/[area] route. |
| `platform/apps/web/app/locations/areas.ts` | Frontend data, routes or metadata for areas. |
| `platform/apps/web/app/locations/locations.css` | Styles for locations. |
| `platform/apps/web/app/locations/page.tsx` | Next.js page for the locations route. |
| `platform/apps/web/app/modern-refresh.css` | Styles for modern refresh. |
| `platform/apps/web/app/page.tsx` | Next.js page for the home route. |
| `platform/apps/web/app/portal-refresh.css` | Styles for portal refresh. |
| `platform/apps/web/app/provider/[id]/page.tsx` | Next.js page for the provider/[id] route. |
| `platform/apps/web/app/provider/[id]/ProfileClient.tsx` | React component for profile client. |
| `platform/apps/web/app/PublicNav.tsx` | React component for public nav. |
| `platform/apps/web/app/robots.ts` | Frontend data, routes or metadata for robots. |
| `platform/apps/web/app/search/ComparePanel.tsx` | React component for compare panel. |
| `platform/apps/web/app/search/layout.tsx` | Next.js layout and metadata for search. |
| `platform/apps/web/app/search/ListingPriceSummary.tsx` | React component for listing price summary. |
| `platform/apps/web/app/search/ListingTrust.tsx` | React component for listing trust. |
| `platform/apps/web/app/search/LocationType.tsx` | React component for location type. |
| `platform/apps/web/app/search/page.tsx` | Next.js page for the search route. |
| `platform/apps/web/app/search/QuestionsToAsk.tsx` | React component for questions to ask. |
| `platform/apps/web/app/search/ResultsMap.tsx` | React component for results map. |
| `platform/apps/web/app/seo.ts` | Frontend data, routes or metadata for seo. |
| `platform/apps/web/app/services/[id]/page.tsx` | Next.js page for the services/[id] route. |
| `platform/apps/web/app/services/[id]/ProfileClient.tsx` | React component for profile client. |
| `platform/apps/web/app/services/journeyGroups.ts` | Frontend data, routes or metadata for journey groups. |
| `platform/apps/web/app/services/layout.tsx` | Next.js layout and metadata for services. |
| `platform/apps/web/app/services/page.tsx` | Next.js page for the services route. |
| `platform/apps/web/app/services/ServicePrices.tsx` | React component for service prices. |
| `platform/apps/web/app/services/services.css` | Styles for services. |
| `platform/apps/web/app/sitemap.ts` | Frontend data, routes or metadata for sitemap. |
| `platform/apps/web/CONTENT_REVIEW.md` | Repository file for content review md. |
| `platform/apps/web/Dockerfile` | Container build instructions for dockerfile. |
| `platform/apps/web/Dockerfile.local-preview` | Container build instructions for dockerfile local preview. |
| `platform/apps/web/Dockerfile.public-preview` | Container build instructions for dockerfile public preview. |
| `platform/apps/web/eslint.config.mjs` | Repository file for eslint config mjs. |
| `platform/apps/web/next-env.d.ts` | Repository file for next env d ts. |
| `platform/apps/web/next.config.ts` | Repository file for next config ts. |
| `platform/apps/web/npm-audit-before-repair.json` | Recorded npm audit before repair analysis or audit data. |
| `platform/apps/web/package-lock.json` | Locked npm dependency graph for reproducible installs. |
| `platform/apps/web/package-lock.json.pre-v278-repair` | Historical temporary or backup copy of package lock json pre v278 repair; not the active file. |
| `platform/apps/web/package.json` | Frontend package dependencies and npm scripts. |
| `platform/apps/web/package.json.pre-v278-repair` | Historical temporary or backup copy of package json pre v278 repair; not the active file. |
| `platform/apps/web/public/.gitkeep` | Repository file for gitkeep. |
| `platform/apps/web/public/garden-hero.png` | Image asset used by the public portal: garden hero. |
| `platform/apps/web/SEARCH_LAUNCH.md` | Repository file for search launch md. |
| `platform/apps/web/tsconfig.json` | JSON configuration or data for tsconfig. |
| `platform/apps/web/tsconfig.tsbuildinfo` | TypeScript incremental build metadata snapshot. |
| `platform/apps/worker/README.md` | Overview and usage guidance for platform/apps/worker. |
| `platform/CHANGELOG.md` | Release history and changes for this application snapshot. |
| `platform/CHANGELOG.md.tmp` | Historical temporary or backup copy of changelog md tmp; not the active file. |
| `platform/docker-compose.build-ca.override.yml` | YAML configuration for docker compose build ca override. |
| `platform/docker-compose.fresh-preview.yml` | YAML configuration for docker compose fresh preview. |
| `platform/docker-compose.yml` | YAML configuration for docker compose. |
| `platform/docs/ARCHITECTURE-DECISIONS.md` | Documentation: Architecture decisions – initial baseline. |
| `platform/docs/AUTOMATIC-PROVIDER-APPROVAL.md` | Documentation: Automatic provider verification and approval. |
| `platform/docs/BUSINESS-ACCOUNT-OPERATIONS.md` | Documentation: Business accounts: verification and recovery. |
| `platform/docs/CLASSIFICATION-RECONCILIATION-2026-12-04.json` | Recorded classification reconciliation 2026 12 04 analysis or audit data. |
| `platform/docs/CLASSIFICATION-RECONCILIATION-AFTER-2026-12-04.json` | Recorded classification reconciliation after 2026 12 04 analysis or audit data. |
| `platform/docs/COMPANY-WEBSITE-DISCOVERY.md` | Documentation: Company-linked website discovery and automatic approval (v2.6.1). |
| `platform/docs/DEVELOPMENT-HANDOVER.md` | Documentation: Waylanta development handover. |
| `platform/docs/FIVE-STAGE-ACCEPTANCE-PLAN.md` | Documentation: Everguide five-stage implementation acceptance plan. |
| `platform/docs/GOOGLE-PLACES-SETUP.md` | Documentation: Google Places API setup. |
| `platform/docs/history/DEVELOPMENT-HANDOVER-2026-11-18.md` | Documentation: Everguide development handover. |
| `platform/docs/history/IMPLEMENTATION-ROADMAP-2026-11-26.md` | Documentation: Everguide implementation roadmap. |
| `platform/docs/IDENTITY-AND-BRANCH-REVIEW.md` | Documentation: Website identity and branch review (v2.4.0). |
| `platform/docs/IMPLEMENTATION-ROADMAP.md` | Documentation: Waylanta implementation roadmap. |
| `platform/docs/local-docker-builds-tls-inspection.md` | Documentation: Local Docker builds behind TLS inspection. |
| `platform/docs/OVERTURE-AUTOMATIC-APPROVAL.md` | Documentation: Overture-only discovery and automatic enrichment approval. |
| `platform/docs/OVERTURE-CLASSIFICATION-IMPACT-EC2V.md` | Documentation: Overture classification impact: EC2V investigation. |
| `platform/docs/PRICE-AUTOMATIC-REVIEW.md` | Documentation: Automatic price review. |
| `platform/docs/PRICE-QUALITY-ASSESSMENT-2026-12-04.md` | Documentation: Price quality assessment — 4 December 2026. |
| `platform/docs/PRICE-QUALITY-SNAPSHOT-2026-12-04.json` | Recorded price quality snapshot 2026 12 04 analysis or audit data. |
| `platform/docs/PRODUCT-REQUIREMENTS.md` | Documentation: Waylanta product requirements. |
| `platform/docs/PROVIDER-QUALITY-GUARDRAILS.md` | Documentation: Provider quality guardrails (v1.4.0). |
| `platform/docs/RELATED-SERVICES-PILOT-2026-11-18.json` | Recorded related services pilot 2026 11 18 analysis or audit data. |
| `platform/docs/RELATED-SERVICES-PILOT.md` | Documentation: Related services: initial Overture coverage pilot. |
| `platform/docs/RELEASE-PACKAGING.md` | Documentation: Everguide release packaging. |
| `platform/docs/REPOSITORY-FILES.md` | This path-sorted catalogue of non-ignored repository files. |
| `platform/docs/REVIEWER-CREDENTIAL-OPERATIONS.md` | Documentation: Reviewer credential operations. |
| `platform/docs/SOURCE-PERMISSIONS.md` | Documentation: Source research and reuse policy — v0.5.2. |
| `platform/docs/STAGE3-EVIDENCE-DATA-DICTIONARY.md` | Documentation: Stage 3 — Evidence data dictionary and operating boundary. |
| `platform/docs/TEAM-HANDOVER.md` | Detailed engineering and operations handover, including the Render public-launch plan. |
| `platform/docs/TECHNICAL-REQUIREMENTS.md` | Documentation: Waylanta technical requirements and delivery milestones. |
| `platform/docs/THURROCK-CANDIDATE-QUALITY-REVIEW.md` | Documentation: Thurrock Overture candidate quality review. |
| `platform/docs/VALIDATION.md` | Documentation: Everguide validation. |
| `platform/docs/WEBSITE-DISCOVERY.md` | Documentation: Automatic website discovery — v0.6.1. |
| `platform/docs/WEBSITE-VERIFICATION.md` | Documentation: Website candidate verification (v0.8.0). |
| `platform/docs/WORKFLOW_DIAGRAMs.docx` | Word document containing the project workflow diagrams. |
| `platform/docs/WORKFLOWS.md` | Documentation: Waylanta workflow diagrams. |
| `platform/preview/nginx.conf` | Configuration for nginx. |
| `platform/README.md` | Overview and usage guidance for platform. |
| `platform/RELEASE-MANIFEST.json` | Historical release packaging and validation manifest. |
| `platform/RENDER_DEPLOYMENT.md` | Repository file for render deployment md. |
| `platform/scripts/audit_overture_conflicts.py` | Operational or packaging script for audit overture conflicts. |
| `platform/scripts/deploy-local.sh` | Operational or packaging script for deploy local. |
| `platform/scripts/package-release.sh` | Operational or packaging script for package release. |
| `platform/scripts/package_release.py` | Operational or packaging script for package release. |
| `platform/scripts/start-fresh-preview.ps1` | Operational or packaging script for start fresh preview. |
| `platform/scripts/stop-local.sh` | Operational or packaging script for stop local. |
| `platform/scripts/validate-docker.sh` | Operational or packaging script for validate docker. |
| `platform/scripts/validate.sh` | Operational or packaging script for validate. |
| `platform/stage1_api_patch.py` | Python utility for stage1 api patch. |
| `platform/stage1_task_patch.py` | Python utility for stage1 task patch. |
| `platform/VERSION` | Application version identifier used by packaging. |
| `release_v2.8.0/.dockerignore` | Historical 2.8.0 snapshot: Patterns excluded from the Docker build context. |
| `release_v2.8.0/.env.example` | Historical 2.8.0 snapshot: Example environment settings; template values only. |
| `release_v2.8.0/.gitignore` | Historical 2.8.0 snapshot: Patterns excluded from Git discovery. |
| `release_v2.8.0/apps/api/alembic.ini` | Historical 2.8.0 snapshot: Repository file for alembic ini. |
| `release_v2.8.0/apps/api/app/__init__.py` | Historical 2.8.0 snapshot: Initialises the Python application package. |
| `release_v2.8.0/apps/api/app/approval_policy.py` | Historical 2.8.0 snapshot: Shared, side-effect-free approval gates used by every discovery adapter. |
| `release_v2.8.0/apps/api/app/candidate_quality.py` | Historical 2.8.0 snapshot: Conservative service classification and candidate-quality helpers. |
| `release_v2.8.0/apps/api/app/celery_app.py` | Historical 2.8.0 snapshot: Python application module for celery app. |
| `release_v2.8.0/apps/api/app/companies_house.py` | Historical 2.8.0 snapshot: Python application module for companies house. |
| `release_v2.8.0/apps/api/app/company_classification.py` | Historical 2.8.0 snapshot: Conservative, explainable triage for Companies House SIC 96030 candidates. |
| `release_v2.8.0/apps/api/app/config.py` | Historical 2.8.0 snapshot: Python application module for config. |
| `release_v2.8.0/apps/api/app/database.py` | Historical 2.8.0 snapshot: Python application module for database. |
| `release_v2.8.0/apps/api/app/identity_assessment.py` | Historical 2.8.0 snapshot: Idempotent, review-only identity and branch assessment helpers. |
| `release_v2.8.0/apps/api/app/identity_rules.py` | Historical 2.8.0 snapshot: Pure identity classification and retained-evidence assessment rules. |
| `release_v2.8.0/apps/api/app/identity_tasks.py` | Historical 2.8.0 snapshot: Chunked, resumable background identity and branch assessment. |
| `release_v2.8.0/apps/api/app/main.py` | Historical 2.8.0 snapshot: Python application module for main. |
| `release_v2.8.0/apps/api/app/matching.py` | Historical 2.8.0 snapshot: Conservative matching helpers for provider and source-observation review. |
| `release_v2.8.0/apps/api/app/models.py` | Historical 2.8.0 snapshot: Python application module for models. |
| `release_v2.8.0/apps/api/app/overture_approval.py` | Historical 2.8.0 snapshot: Evidence-led Overture candidate assessment for automated Everguide publication. |
| `release_v2.8.0/apps/api/app/overture_feed.py` | Historical 2.8.0 snapshot: Geographically scoped ingestion of the latest Overture Places release. |
| `release_v2.8.0/apps/api/app/overture_tasks.py` | Historical 2.8.0 snapshot: Persist and process Overture Places observations through the evidence-led pipeline. |
| `release_v2.8.0/apps/api/app/provider_approval.py` | Historical 2.8.0 snapshot: Deterministic high-confidence provider auto-approval rules. |
| `release_v2.8.0/apps/api/app/routers/__init__.py` | Historical 2.8.0 snapshot: Initialises the API router package. |
| `release_v2.8.0/apps/api/app/routers/companies_house.py` | Historical 2.8.0 snapshot: FastAPI endpoints for companies house. |
| `release_v2.8.0/apps/api/app/routers/company_websites.py` | Historical 2.8.0 snapshot: FastAPI endpoints for company websites. |
| `release_v2.8.0/apps/api/app/routers/discovery.py` | Historical 2.8.0 snapshot: FastAPI endpoints for discovery. |
| `release_v2.8.0/apps/api/app/routers/enrichment.py` | Historical 2.8.0 snapshot: FastAPI endpoints for enrichment. |
| `release_v2.8.0/apps/api/app/routers/identity_review.py` | Historical 2.8.0 snapshot: FastAPI endpoints for identity review. |
| `release_v2.8.0/apps/api/app/routers/overture.py` | Historical 2.8.0 snapshot: FastAPI endpoints for overture. |
| `release_v2.8.0/apps/api/app/routers/providers.py` | Historical 2.8.0 snapshot: FastAPI endpoints for providers. |
| `release_v2.8.0/apps/api/app/routers/website_discovery.py` | Historical 2.8.0 snapshot: FastAPI endpoints for website discovery. |
| `release_v2.8.0/apps/api/app/schemas.py` | Historical 2.8.0 snapshot: Python application module for schemas. |
| `release_v2.8.0/apps/api/app/search_providers.py` | Historical 2.8.0 snapshot: Provider-independent web search adapters for Everguide. |
| `release_v2.8.0/apps/api/app/tasks.py` | Historical 2.8.0 snapshot: Python application module for tasks. |
| `release_v2.8.0/apps/api/app/website_checks.py` | Historical 2.8.0 snapshot: Conservative checks for independently discovered website candidates. |
| `release_v2.8.0/apps/api/Dockerfile` | Historical 2.8.0 snapshot: Container build instructions for dockerfile. |
| `release_v2.8.0/apps/api/migrations/env.py` | Historical 2.8.0 snapshot: Python utility for env. |
| `release_v2.8.0/apps/api/migrations/script.py.mako` | Historical 2.8.0 snapshot: Repository file for script py mako. |
| `release_v2.8.0/apps/api/migrations/versions/0001_enable_postgis.py` | Historical 2.8.0 snapshot: Alembic database migration for enable postgis. |
| `release_v2.8.0/apps/api/migrations/versions/0002_core_directory.py` | Historical 2.8.0 snapshot: Alembic database migration for core directory. |
| `release_v2.8.0/apps/api/migrations/versions/0003_discovery_runs.py` | Historical 2.8.0 snapshot: Alembic database migration for discovery runs. |
| `release_v2.8.0/apps/api/migrations/versions/0004_source_permissions.py` | Historical 2.8.0 snapshot: Alembic database migration for source permissions. |
| `release_v2.8.0/apps/api/migrations/versions/0005_website_discovery.py` | Historical 2.8.0 snapshot: Alembic database migration for website discovery. |
| `release_v2.8.0/apps/api/migrations/versions/0006_website_verification.py` | Historical 2.8.0 snapshot: Alembic database migration for website verification. |
| `release_v2.8.0/apps/api/migrations/versions/0007_verification_run_tracking.py` | Historical 2.8.0 snapshot: Alembic database migration for verification run tracking. |
| `release_v2.8.0/apps/api/migrations/versions/0008_auto_provider_approval.py` | Historical 2.8.0 snapshot: Alembic database migration for auto provider approval. |
| `release_v2.8.0/apps/api/migrations/versions/0009_expand_website_candidate_status.py` | Historical 2.8.0 snapshot: Alembic database migration for expand website candidate status. |
| `release_v2.8.0/apps/api/migrations/versions/0010_provider_quality_status.py` | Historical 2.8.0 snapshot: Alembic database migration for provider quality status. |
| `release_v2.8.0/apps/api/migrations/versions/0011_provider_quality_actions.py` | Historical 2.8.0 snapshot: Alembic database migration for provider quality actions. |
| `release_v2.8.0/apps/api/migrations/versions/0012_provider_display_name.py` | Historical 2.8.0 snapshot: Alembic database migration for provider display name. |
| `release_v2.8.0/apps/api/migrations/versions/0013_companies_house_reset.py` | Historical 2.8.0 snapshot: Alembic database migration for companies house reset. |
| `release_v2.8.0/apps/api/migrations/versions/0014_candidate_classification.py` | Historical 2.8.0 snapshot: Alembic database migration for candidate classification. |
| `release_v2.8.0/apps/api/migrations/versions/0015_company_profile_enrichment.py` | Historical 2.8.0 snapshot: Alembic database migration for company profile enrichment. |
| `release_v2.8.0/apps/api/migrations/versions/0016_interrupted_enrichment.py` | Historical 2.8.0 snapshot: Alembic database migration for interrupted enrichment. |
| `release_v2.8.0/apps/api/migrations/versions/0017_company_website_discovery.py` | Historical 2.8.0 snapshot: Alembic database migration for company website discovery. |
| `release_v2.8.0/apps/api/migrations/versions/0018_identity_branch_review.py` | Historical 2.8.0 snapshot: Alembic database migration for identity branch review. |
| `release_v2.8.0/apps/api/migrations/versions/0019_identity_assessment_runs.py` | Historical 2.8.0 snapshot: Alembic database migration for identity assessment runs. |
| `release_v2.8.0/apps/api/migrations/versions/0020_overture_production_pipeline.py` | Historical 2.8.0 snapshot: Alembic database migration for overture production pipeline. |
| `release_v2.8.0/apps/api/requirements.txt` | Historical 2.8.0 snapshot: Dependency or text specification for requirements. |
| `release_v2.8.0/apps/api/tests/test_auto_approval_extraction.py` | Historical 2.8.0 snapshot: Automated tests for auto approval extraction. |
| `release_v2.8.0/apps/api/tests/test_candidate_quality.py` | Historical 2.8.0 snapshot: Automated tests for candidate quality. |
| `release_v2.8.0/apps/api/tests/test_companies_house_enrichment.py` | Historical 2.8.0 snapshot: Automated tests for companies house enrichment. |
| `release_v2.8.0/apps/api/tests/test_company_classification.py` | Historical 2.8.0 snapshot: Automated tests for company classification. |
| `release_v2.8.0/apps/api/tests/test_directory.py` | Historical 2.8.0 snapshot: Automated tests for directory. |
| `release_v2.8.0/apps/api/tests/test_discovery.py` | Historical 2.8.0 snapshot: Automated tests for discovery. |
| `release_v2.8.0/apps/api/tests/test_health.py` | Historical 2.8.0 snapshot: Automated tests for health. |
| `release_v2.8.0/apps/api/tests/test_identity_assessment_safety.py` | Historical 2.8.0 snapshot: Automated tests for identity assessment safety. |
| `release_v2.8.0/apps/api/tests/test_identity_review.py` | Historical 2.8.0 snapshot: Automated tests for identity review. |
| `release_v2.8.0/apps/api/tests/test_manual_first_schedule.py` | Historical 2.8.0 snapshot: Automated tests for manual first schedule. |
| `release_v2.8.0/apps/api/tests/test_matching.py` | Historical 2.8.0 snapshot: Automated tests for matching. |
| `release_v2.8.0/apps/api/tests/test_migration_revision_length.py` | Historical 2.8.0 snapshot: Automated tests for migration revision length. |
| `release_v2.8.0/apps/api/tests/test_overture_api.py` | Historical 2.8.0 snapshot: Automated tests for overture api. |
| `release_v2.8.0/apps/api/tests/test_overture_approval.py` | Historical 2.8.0 snapshot: Automated tests for overture approval. |
| `release_v2.8.0/apps/api/tests/test_overture_feed.py` | Historical 2.8.0 snapshot: Automated tests for overture feed. |
| `release_v2.8.0/apps/api/tests/test_overture_feed.py.before-fixture-fix` | Historical 2.8.0 snapshot: Historical pre-fix copy of the overture feed py tests. |
| `release_v2.8.0/apps/api/tests/test_overture_pipeline.py` | Historical 2.8.0 snapshot: Automated tests for overture pipeline. |
| `release_v2.8.0/apps/api/tests/test_overture_pipeline.py.before-in-assertion-fix` | Historical 2.8.0 snapshot: Historical pre-fix copy of the overture pipeline py tests. |
| `release_v2.8.0/apps/api/tests/test_overture_v274.py` | Historical 2.8.0 snapshot: Automated tests for overture v274. |
| `release_v2.8.0/apps/api/tests/test_postcode_county_enrichment.py` | Historical 2.8.0 snapshot: Automated tests for postcode county enrichment. |
| `release_v2.8.0/apps/api/tests/test_provider_approval.py` | Historical 2.8.0 snapshot: Automated tests for provider approval. |
| `release_v2.8.0/apps/api/tests/test_provider_identity_rules.py` | Historical 2.8.0 snapshot: Automated tests for provider identity rules. |
| `release_v2.8.0/apps/api/tests/test_shared_approval_policy.py` | Historical 2.8.0 snapshot: Automated tests for shared approval policy. |
| `release_v2.8.0/apps/api/tests/test_stage1_overture_first.py` | Historical 2.8.0 snapshot: Automated tests for stage1 overture first. |
| `release_v2.8.0/apps/api/tests/test_website_checks.py` | Historical 2.8.0 snapshot: Automated tests for website checks. |
| `release_v2.8.0/apps/web/.dockerignore` | Historical 2.8.0 snapshot: Patterns excluded from the Docker build context. |
| `release_v2.8.0/apps/web/app/admin/page.tsx` | Historical 2.8.0 snapshot: Next.js page for the admin route. |
| `release_v2.8.0/apps/web/app/globals.css` | Historical 2.8.0 snapshot: Styles for globals. |
| `release_v2.8.0/apps/web/app/layout.tsx` | Historical 2.8.0 snapshot: Next.js layout and metadata for the public application. |
| `release_v2.8.0/apps/web/app/page.tsx` | Historical 2.8.0 snapshot: Next.js page for the home route. |
| `release_v2.8.0/apps/web/app/search/page.tsx` | Historical 2.8.0 snapshot: Next.js page for the search route. |
| `release_v2.8.0/apps/web/Dockerfile` | Historical 2.8.0 snapshot: Container build instructions for dockerfile. |
| `release_v2.8.0/apps/web/eslint.config.mjs` | Historical 2.8.0 snapshot: Repository file for eslint config mjs. |
| `release_v2.8.0/apps/web/next-env.d.ts` | Historical 2.8.0 snapshot: Repository file for next env d ts. |
| `release_v2.8.0/apps/web/next.config.ts` | Historical 2.8.0 snapshot: Repository file for next config ts. |
| `release_v2.8.0/apps/web/npm-audit-before-repair.json` | Historical 2.8.0 snapshot: Recorded npm audit before repair analysis or audit data. |
| `release_v2.8.0/apps/web/package-lock.json` | Historical 2.8.0 snapshot: Locked npm dependency graph for reproducible installs. |
| `release_v2.8.0/apps/web/package.json` | Historical 2.8.0 snapshot: Frontend package dependencies and npm scripts. |
| `release_v2.8.0/apps/web/public/.gitkeep` | Historical 2.8.0 snapshot: Repository file for gitkeep. |
| `release_v2.8.0/apps/web/tsconfig.json` | Historical 2.8.0 snapshot: JSON configuration or data for tsconfig. |
| `release_v2.8.0/apps/web/tsconfig.tsbuildinfo` | Historical 2.8.0 snapshot: TypeScript incremental build metadata snapshot. |
| `release_v2.8.0/apps/worker/README.md` | Historical 2.8.0 snapshot: Overview and usage guidance for release_v2.8.0/apps/worker. |
| `release_v2.8.0/CHANGELOG.md` | Historical 2.8.0 snapshot: Release history and changes for this application snapshot. |
| `release_v2.8.0/docker-compose.yml` | Historical 2.8.0 snapshot: YAML configuration for docker compose. |
| `release_v2.8.0/docs/ARCHITECTURE-DECISIONS.md` | Historical 2.8.0 snapshot: Documentation: Architecture decisions – initial baseline. |
| `release_v2.8.0/docs/AUTOMATIC-PROVIDER-APPROVAL.md` | Historical 2.8.0 snapshot: Documentation: Automatic provider verification and approval. |
| `release_v2.8.0/docs/COMPANY-WEBSITE-DISCOVERY.md` | Historical 2.8.0 snapshot: Documentation: Company-linked website discovery and automatic approval (v2.6.1). |
| `release_v2.8.0/docs/GOOGLE-PLACES-SETUP.md` | Historical 2.8.0 snapshot: Documentation: Google Places API setup. |
| `release_v2.8.0/docs/IDENTITY-AND-BRANCH-REVIEW.md` | Historical 2.8.0 snapshot: Documentation: Website identity and branch review (v2.4.0). |
| `release_v2.8.0/docs/IMPLEMENTATION-ROADMAP.md` | Historical 2.8.0 snapshot: Documentation: Everguide implementation roadmap. |
| `release_v2.8.0/docs/OVERTURE-AUTOMATIC-APPROVAL.md` | Historical 2.8.0 snapshot: Documentation: Overture discovery and automatic publication. |
| `release_v2.8.0/docs/PROVIDER-QUALITY-GUARDRAILS.md` | Historical 2.8.0 snapshot: Documentation: Provider quality guardrails (v1.4.0). |
| `release_v2.8.0/docs/RELEASE-PACKAGING.md` | Historical 2.8.0 snapshot: Documentation: Everguide release packaging. |
| `release_v2.8.0/docs/SOURCE-PERMISSIONS.md` | Historical 2.8.0 snapshot: Documentation: Source research and reuse policy — v0.5.2. |
| `release_v2.8.0/docs/THURROCK-CANDIDATE-QUALITY-REVIEW.md` | Historical 2.8.0 snapshot: Documentation: Thurrock Overture candidate quality review. |
| `release_v2.8.0/docs/WEBSITE-DISCOVERY.md` | Historical 2.8.0 snapshot: Documentation: Automatic website discovery — v0.6.1. |
| `release_v2.8.0/docs/WEBSITE-VERIFICATION.md` | Historical 2.8.0 snapshot: Documentation: Website candidate verification (v0.8.0). |
| `release_v2.8.0/README.md` | Historical 2.8.0 snapshot: Overview and usage guidance for release_v2.8.0. |
| `release_v2.8.0/RELEASE-MANIFEST.json` | Historical 2.8.0 snapshot: Historical release packaging and validation manifest. |
| `release_v2.8.0/scripts/deploy-local.sh` | Historical 2.8.0 snapshot: Operational or packaging script for deploy local. |
| `release_v2.8.0/scripts/package-release.sh` | Historical 2.8.0 snapshot: Operational or packaging script for package release. |
| `release_v2.8.0/scripts/package_release.py` | Historical 2.8.0 snapshot: Operational or packaging script for package release. |
| `release_v2.8.0/scripts/stop-local.sh` | Historical 2.8.0 snapshot: Operational or packaging script for stop local. |
| `release_v2.8.0/VERSION` | Historical 2.8.0 snapshot: Application version identifier used by packaging. |
| `render.yaml` | YAML configuration for render. |
| `stage1-provider-bypass-closure.patch` | Historical source patch for stage1 provider bypass closure. |
