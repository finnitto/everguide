"""Opt-in integration checks; all test data is rolled back."""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.new_listing_handoff import _lock_destination_for_insert, insert_prepared_draft
from test_new_listing_handoff import prepared


@pytest.fixture
def engine():
    url = os.environ.get("HANDOFF_TEST_URL")
    if not url:
        pytest.skip("No isolated PostgreSQL test database configured")
    engine = create_engine(url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT current_database()" )).scalar() == "waylanta_fresh_20261207"
    yield engine
    engine.dispose()


def test_postgres_insert_and_replay_roll_back_cleanly(engine):
    with engine.connect() as conn:
        outer = conn.begin()
        with Session(bind=conn) as db:
            assert insert_prepared_draft(db, prepared(), reviewer="integration-test")["status"] == "inserted_draft"
            assert insert_prepared_draft(db, prepared(), reviewer="integration-test")["status"] == "skip_existing_overture_id"
        outer.rollback()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM overture_candidates WHERE gers_id='new-id'" )).scalar() == 0


def test_postgres_write_lock_blocks_concurrent_registration(engine):
    with engine.connect() as first, engine.connect() as second:
        with Session(bind=first) as db:
            _lock_destination_for_insert(db)
            second.execute(text("SET LOCAL lock_timeout = '100ms'"))
            with pytest.raises(OperationalError):
                second.execute(text("LOCK TABLE provider_access_requests IN ROW EXCLUSIVE MODE"))
            second.rollback()
            db.rollback()
