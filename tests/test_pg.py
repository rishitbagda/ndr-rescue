"""The Postgres store, run against a real database when one is available.

    DATABASE_URL=postgres://... pytest tests/test_pg.py

Skipped otherwise, so the suite stays offline. This is the test that has to run
once before the deploy is trusted, because pg.py is the one file the offline
suite cannot exercise.
"""
import os
import sys
import uuid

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
    # A fresh payload every run: the key is derived from it, and this test
    # finishes its row, so a fixed payload makes the second run against the same
    # database find a finished key and read that as "already done". A test that
    # only passes on a fresh database is a test that lies the second time.
    payload = {"date": "2026-12-24", "slot": "evening",
               "run": uuid.uuid4().hex}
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


def test_recent_lists_the_newest_first(st):
    from app import state
    old = state.new("PGRECENT-OLD", "AWB-OLD", "NDR-OLD", "ADDRESS_ISSUE", "en")
    new = state.new("PGRECENT-NEW", "AWB-NEW", "NDR-NEW", "ADDRESS_ISSUE", "en")
    st.save(old, "2026-12-23T09:00:00+05:30")
    st.save(new, "2026-12-23T10:00:00+05:30")
    ids = [row["conversation_id"] for row in st.recent()]
    assert ids.index("PGRECENT-NEW") < ids.index("PGRECENT-OLD")


def test_recent_writes_carries_the_conversation_it_belongs_to(st):
    """The ledger page reads this, so the row has to know which thread it came
    from: the write table itself only stores the awb."""
    from app import state
    conv = state.new("PGWRITES1", "AWB-PGWRITES", "NDR-PGWRITES",
                     "ADDRESS_ISSUE", "en")
    st.save(conv, AT)
    key, _ = st.reserve("AWB-PGWRITES", "reattempt",
                        {"date": "2026-12-24", "slot": "evening"}, AT)
    st.finish(key, "done", {"ok": True}, AT)

    rows = {row["key"]: row for row in st.recent_writes(500)}
    assert key in rows
    assert rows[key]["status"] == "done"
    assert rows[key]["action"] == "reattempt"
    assert rows[key]["conversation_id"] == "PGWRITES1"


def test_recent_writes_puts_the_newest_first(st):
    older, _ = st.reserve("AWB-PGORDER", "rto", {"reason": "refused"},
                          "2026-12-23T09:00:00+05:30")
    newer, _ = st.reserve("AWB-PGORDER", "opt_out", {},
                          "2026-12-23T10:00:00+05:30")

    order = [row["key"] for row in st.recent_writes(500)]
    assert order.index(newer) < order.index(older)


def test_suppressions_lists_the_opt_out_list_newest_first(st):
    """The eligibility check reads is_suppressed(); the page reads this. Both
    have to see the same list."""
    st.suppress("9000000010", "asked to stop", "2026-12-23T09:00:00+05:30")
    st.suppress("9000000011", "stop wasting my time",
                "2026-12-23T10:00:00+05:30")

    rows = st.suppressions(500)
    by_phone = {row["phone"]: row for row in rows}
    assert by_phone["9000000011"]["reason"] == "stop wasting my time"
    assert by_phone["9000000010"]["reason"] == "asked to stop"
    order = [row["phone"] for row in rows]
    assert order.index("9000000011") < order.index("9000000010")
    assert st.is_suppressed("9000000011")
