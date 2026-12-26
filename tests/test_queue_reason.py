"""Why a conversation is on the desk's queue.

Four things put a row there and each has its own sentence. The page used to say
"a message arrived after the booking" for every row carrying `needs_person`,
which is two unrelated events: a customer writing after the booking, and a
reminder that went unanswered. On the deployed queue that was fifteen of
nineteen rows, all of them reminders, all of them described as if the customer
had written in.

Every test here drives the real path - start, remind, expire, handle - so the
sentence is checked against the turn the machine actually writes.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import extras, flow, state, store as store_module

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)
NDR = {
    "ndr_id": "NDR-REASON-1",
    "awb": "DLV583F100001",
    "reason_code": "CUSTOMER_NOT_REACHABLE",
    "brand": "Wakefit",
    "customer": {"phone": "9100000011", "preferred_language": "hinglish"},
    "address": {"city": "Delhi"},
}


class FakeTms:
    """A delivery system that accepts everything and writes nothing real."""

    def shipment(self, awb):
        from app import tms
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def reattempt(self, awb, payload, key):
        from app import tms
        return tms.Result(200, {"ok": True}, 1, True)


@pytest.fixture
def store():
    """A store of its own per test, so one row cannot see another's."""
    handle = store_module.Store()
    yield handle
    handle.close()


def started(store):
    conv, _ = flow.start(NDR, AT, store, FakeTms(), TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    return conv


def test_a_reminder_nobody_answered_says_so(store):
    conv = started(store)
    conv, messages = flow.remind(conv, AT, store)
    assert messages, "the reminder went out"

    conv, _ = flow.expire(conv, AT, store)
    assert conv["state"] == state.NO_REPLY
    reason = extras.queue_reason(conv, [])
    assert reason == "the reminder went unanswered, so the desk has it"
    assert "message arrived" not in reason, (
        "the customer never wrote in, which is the whole point of this row")


def test_a_message_after_the_booking_says_that(store, monkeypatch):
    conv = started(store)
    monkeypatch.setattr(
        flow.extract, "classify",
        lambda text, today, language="en", **kw: {
            "intent": "reattempt", "slots": {"date": "2026-12-24",
                                             "slot": "evening"}},
    )
    conv, _ = flow.handle(conv, "kal shaam bhej do", AT, store, FakeTms(), TODAY)
    assert conv.get("awaiting_confirm") is True
    conv, _ = flow.handle(conv, "haan sahi hai", AT, store, FakeTms(), TODAY)
    assert conv["state"] == state.REATTEMPT

    conv, messages = flow.handle(conv, "actually make it morning", AT, store,
                                 FakeTms(), TODAY)
    assert messages == [], "the machine stays quiet after the booking"
    reason = extras.queue_reason(conv, [])
    assert reason == "the customer wrote after the booking, so a person has to look at it"


def test_an_unknown_write_says_that_first(store):
    conv = started(store)
    conv, _ = flow.remind(conv, AT, store)
    conv, _ = flow.expire(conv, AT, store)
    reason = extras.queue_reason(conv, ["unknown"])
    assert reason.startswith("a write to the delivery system did not confirm")


def test_a_handoff_keeps_the_machines_own_reason(store, monkeypatch):
    conv = started(store)
    monkeypatch.setattr(
        flow.extract, "classify",
        lambda text, today, language="en", **kw: {"intent": "unknown", "slots": {}},
    )
    conv, _ = flow.handle(conv, "hmm", AT, store, FakeTms(), TODAY)
    conv, _ = flow.handle(conv, "hmm again", AT, store, FakeTms(), TODAY)
    assert conv["state"] == state.HUMAN_TAKEOVER
    reason = extras.queue_reason(conv, [])
    assert reason == "still unclassified", "the machine's own words, not ours"
