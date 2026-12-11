import os
import subprocess
import sys

import pytest

from app.config import Settings


@pytest.mark.parametrize(
    ("supplied", "expected"),
    [
        ("postgres://u:p@db/example", "postgresql+psycopg://u:p@db/example"),
        ("postgresql://u:p@db/example", "postgresql+psycopg://u:p@db/example"),
        ("postgresql+psycopg://u:p@db/example", "postgresql+psycopg://u:p@db/example"),
    ],
)
def test_database_url_accepts_render_and_existing_formats(supplied, expected):
    assert Settings(_env_file=None, database_url=supplied).database_url == expected


def test_staging_can_disable_every_scheduled_task():
    environment = dict(os.environ, OVERTURE_FEED_ENABLED="false",
                       OVERTURE_SCHEDULED_TASKS_ENABLED="false",
                       OVERTURE_AUTO_PUBLISH="false", OVERTURE_WATCHDOG_ENABLED="false")
    result = subprocess.run(
        [sys.executable, "-c", "from app.celery_app import celery_app; assert not celery_app.conf.beat_schedule"],
        env=environment, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_watchdog_remains_enabled_by_default():
    assert Settings(_env_file=None).overture_watchdog_enabled is True
