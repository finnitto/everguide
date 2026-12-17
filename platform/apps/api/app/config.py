from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, SecretStr, field_validator

class Settings(BaseSettings):
    app_name: str = "Everguide"
    app_env: str = "development"
    app_version: str = "2.8.0"
    # Comma-separated browser origins; the local defaults remain unchanged.
    cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    database_url: str = "postgresql+psycopg://everguide:change-this-local-password@db:5432/everguide"
    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = "redis://redis:6379/1"
    celery_result_backend: str = "redis://redis:6379/2"
    companies_house_api_key: str = ""
    companies_house_sic_codes: str = "96030"
    google_places_api_key: str = ""
    brave_search_api_key: str = ""
    search_provider: str = "brave"
    auto_approve_providers: bool = False
    # Kept separate from the legacy Companies House approval switch.
    # Publication remains disabled until the Overture workflow explicitly opts in.
    overture_auto_publish: bool = False
    council_venue_auto_publish: bool = False
    auto_approval_min_confidence: float = 0.94
    # Process each completed Overture import independently of publication.
    overture_auto_process: bool = True
    overture_feed_enabled: bool = True
    overture_related_services_enabled: bool = False
    overture_scheduled_tasks_enabled: bool = False
    overture_watchdog_enabled: bool = True
    # Opt in only on the isolated laptop processing environment.
    new_listing_workflow_enabled: bool = False
    # Enable only on an explicitly configured staging destination.
    new_listing_handoff_enabled: bool = False
    render_workflow_run_key: SecretStr = SecretStr("")
    render_workflow_slug: str = ""
    overture_feed_daily_hour: int = 4
    overture_feed_daily_minute: int = 30
    overture_feed_batch_size: int = 500
    overture_duckdb_memory_limit: str = "2GB"
    overture_duckdb_threads: int = Field(default=2, ge=1, le=8)
    # Deterministic extraction from verified provider websites and linked price-list PDFs.
    # Deterministic source-backed extraction has no external AI/API key cost.
    price_enrichment_enabled: bool = True
    price_enrichment_max_pages: int = 6
    # Follow a short chain of safe, same-host HTTPS redirects while checking sites and prices.
    website_max_redirects: int = Field(default=3, ge=0, le=5)
    # JSON object mapping reviewer IDs to SHA-256 hashes of bearer tokens.
    identity_review_credentials: str = "{}"
    identity_review_credentials_b64: str = ""
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")

    @field_validator("database_url", mode="before")
    @classmethod
    def use_psycopg_for_postgres_urls(cls, value):
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return "postgresql+psycopg://" + value[len("postgres://"):]
            if value.startswith("postgresql://"):
                return "postgresql+psycopg://" + value[len("postgresql://"):]
        return value

settings = Settings()
