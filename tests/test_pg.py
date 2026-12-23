"""The Postgres store, run against a real database when one is available.

    DATABASE_URL=postgres://... pytest tests/test_pg.py

Skipped otherwise, so the suite stays offline. This is the test that has to run
once before the deploy is trusted, because pg.py is the one file the offline
suite cannot exercise.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

URL = os.environ.get("DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set DATABASE_URL to run")

AT = "2026-12-23T10:00:00+05:30"


@pytest.fixture
def st():
    from app.pg import PgStore
    s = PgStore(URL)
    yield s
    s.close()


def test_ping(st):
    assert st.ping()


def test_round_trip_conversation(st):
    from app import state
    conv = state.new("PGTEST1", "AWB1", "NDR1", "ADDRESS_ISSUE", "en")
    st.save(conv, AT)
    assert st.load("PGTEST1")["awb"] == "AWB1"


def test_idempotency_key_survives_a_restart(st):
    payload = {"date": "2026-12-24", "slot": "evening"}
    key, already = st.reserve("AWB-PG", "reattempt", payload, AT)
    assert len(key) == 32
    again, already_again = st.reserve("AWB-PG", "reattempt", payload, AT)
    assert again == key
    assert not already_again

    st.finish(key, "done", {"ok": True}, AT)
    _, done = st.reserve("AWB-PG", "reattempt", payload, AT)
    assert done


def test_suppression(st):
    st.suppress("9000000001", "asked to stop", AT)
    assert st.is_suppressed("9000000001")
