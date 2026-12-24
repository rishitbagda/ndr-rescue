"""The write ledger: the real writes table, and the repeat it is there to show.

The page has to prove the duplicate-safety guarantee, so it reads the same rows
the write path reads: a retry of the same request derives the same key and lands
on the same row, and the row says so.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

AT = "2026-12-23T10:00:00+05:30"
LATER = "2026-12-23T10:05:00+05:30"


def a_conversation(st, conversation_id="NDR1", awb="AWB-1"):
    conv = state.new(conversation_id, awb, conversation_id,
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone="9167021521",
                     brand="Wakefit")
    conv["state"] = state.WRITE_RECONCILED
    conv["outcome"] = state.REATTEMPT
    st.save(conv, AT)
    return conv


def test_a_write_shows_its_key_status_and_answer(client):
    api, st = client
    a_conversation(st)
    key, _ = st.reserve("AWB-1", "reattempt", {"date": "2026-12-24"}, AT)
    st.bump(key, AT)
    st.finish(key, "done", {"ok": True, "booked": "2026-12-24"}, LATER)

    body = api.get("/writes").text
    assert key in body
    assert "reattempt" in body
    assert "done" in body
    assert "booked" in body
    assert "NDR1" in body, "the conversation it belongs to"
    assert "/conversations/NDR1" in body


def test_a_repeated_key_is_called_out_on_the_row(client):
    api, st = client
    a_conversation(st)
    payload = {"date": "2026-12-24"}
    first, _ = st.reserve("AWB-1", "reattempt", payload, AT)
    st.bump(first, AT)
    second, _ = st.reserve("AWB-1", "reattempt", payload, LATER)
    assert second == first, "the same request must derive the same key"
    st.bump(second, LATER)

    body = api.get("/writes").text
    assert "same key used 2 times" in body
    assert body.count(first) == 1, "one row, not two"


def test_the_ledger_is_newest_first(client):
    api, st = client
    a_conversation(st)
    old, _ = st.reserve("AWB-1", "reattempt", {"date": "2026-12-24"}, AT)
    new, _ = st.reserve("AWB-1", "address", {"line1": "x"}, LATER)
    body = api.get("/writes").text
    assert body.index(new) < body.index(old)


def test_an_empty_ledger_says_so(client):
    api, _ = client
    body = api.get("/writes").text
    assert "No write has been attempted yet" in body
