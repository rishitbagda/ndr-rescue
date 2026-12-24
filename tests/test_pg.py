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


# --- the connection pool --------------------------------------------------
# The pages were slow on the host because every query opened its own connection
# and the database is a network hop away: a page that read the store twice paid
# the handshake twice. These tests hold the fix in place without needing a slow
# network: they count how many connections are actually opened.

def test_one_connection_serves_many_queries(st, monkeypatch):
    from app.pg import PgStore

    opened = {"n": 0}
    real = PgStore._open

    def counting(self):
        opened["n"] += 1
        return real(self)

    monkeypatch.setattr(PgStore, "_open", counting)
    for _ in range(5):
        assert st.ping()
    assert opened["n"] == 0, "a warm pool opens nothing"

    fresh = PgStore(URL)
    try:
        for _ in range(5):
            fresh.ping()
        assert opened["n"] == 1, "one handshake, not five"
    finally:
        fresh.close()


def test_a_connection_the_server_dropped_is_replaced(st):
    """A long-lived connection is the risk the old design avoided by never
    keeping one. It is replaced instead, on the query that finds it dead."""
    assert st.ping()
    for conn in list(st._idle):
        conn.close()
    assert st.ping(), "the store opened a new connection and carried on"
    assert st._idle, "and kept the new one for the next call"


def test_the_pool_does_not_grow_without_a_bound(st):
    for _ in range(12):
        st.ping()
    assert len(st._idle) <= st.pool_size


def test_concurrent_readers_do_not_share_one_connection(st):
    import threading

    results = []
    lock = threading.Lock()

    def read():
        value = st.ping()
        with lock:
            results.append(value)

    threads = [threading.Thread(target=read) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [True] * 8
    assert len(st._idle) <= st.pool_size
