from celery import Celery, chain
from celery.schedules import crontab
from app.config import settings

celery_app = Celery("everguide", broker=settings.celery_broker_url,
                    backend=settings.celery_result_backend, include=["app.tasks", "app.companies_house", "app.identity_tasks", "app.overture_tasks", "app.overture_feed", "app.pricing_enrichment", "app.place_identity_discovery", "app.overture_location_review", "app.council_venue_tasks"])
celery_app.conf.update(task_serializer="json", accept_content=["json"],
                       result_serializer="json", timezone="Europe/London",
                       enable_utc=True, task_acks_late=True, worker_prefetch_multiplier=1)


# Weekly England-wide discovery cycle. It searches first, then queues a bounded
# verification run for the resulting backlog.
celery_app.conf.beat_schedule = {
    "overture-latest-release-check-daily": {
        "task": "everguide.overture.poll_latest_release",
        "schedule": crontab(hour=settings.overture_feed_daily_hour, minute=settings.overture_feed_daily_minute),
        "options": {"expires": 60 * 60 * 20},
    },
    "overture-enrichment-retry-daily": {
        "task": "everguide.overture.retry_awaiting_enrichment",
        "schedule": crontab(hour=5, minute=15),
        "options": {"expires": 60 * 60 * 12},
    },
    "overture-stale-run-recovery-daily": {
        "task": "everguide.overture.reconcile_stale_import_runs",
        "schedule": crontab(hour=5, minute=25),
        "options": {"expires": 60 * 60 * 12},
    },
} if settings.overture_feed_enabled and settings.overture_scheduled_tasks_enabled else {}

# Active, explicitly started runs must recover even when scheduled imports are off.
if settings.overture_watchdog_enabled:
    celery_app.conf.beat_schedule["overture-active-run-watchdog"] = {
        "task": "everguide.overture.recover_stalled_processing_runs",
        "schedule": crontab(minute="*/10"),
        "options": {"expires": 9 * 60},
    }

if settings.overture_auto_publish:
    celery_app.conf.beat_schedule["overture-publication-sweep"] = {
        "task": "everguide.overture.schedule_publication",
        # New-only publication is run-scoped and remains idle until a scan is
        # complete. A one-minute check keeps the local workflow responsive.
        "schedule": crontab(minute="*" if settings.new_listing_workflow_enabled else "*/30"),
        "options": {"expires": 55 if settings.new_listing_workflow_enabled else 25 * 60},
    }
