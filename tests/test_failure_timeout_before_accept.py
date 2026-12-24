"""Case 4: the delivery system times out before it accepts the write.

A timeout cannot be told apart from a lost reply: in both cases we are left
without an answer, and the write may or may not be in the courier's hands. So
the rule is the same for both, and it is the conservative one: never retry on
our own, record the key, hand the conversation to a person. The retry a person
then makes is safe because the key is in the ledger and the delivery system
deduplicates on it, which the last test pins down.
"""
import datetime as dt
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)


class TimeoutTms:
    """The connection dies before the delivery system answers. `landed` stays
    False, which is what makes this the before-acceptance case."""

    def __init__(self):
        self.calls = 0
        self.landed = 0

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def reattempt(self, awb, payload, key):
        self.calls += 1
        raise httpx.ReadTimeout("the delivery system did not answer")

    def address(self, awb, payload, key):
        self.calls += 1
        raise httpx.ReadTimeout("the delivery system did not answer")

    def payment_mode(self, awb, payload, key):
        self.calls += 1
        raise httpx.ReadTimeout("the delivery system did not answer")

    def rto(self, awb, payload, key):
        self.calls += 1
        raise httpx.ReadTimeout("the delivery system did not answer")

    def opt_out(self, awb, key):
        self.calls += 1
        raise httpx.ReadTimeout("the delivery system did not answer")


class DedupeTms:
    """A delivery system that deduplicates on the key, which is what the sandbox
    does. The point of the key is that this is enough to make a retry safe."""

    def __init__(self):
        self.bookings = {}

    def reattempt(self, awb, payload, key):
        if key in self.bookings:
            return tms.Result(200, {"duplicate": True}, 1, True)
        self.bookings[key] = payload
        return tms.Result(200, {"ok": True}, 1, True)


@pytest.fixture
def run(monkeypatch):
    from app import extract, store as store_module

    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": "2026-12-24", "slot": "evening"}})

    st = store_module.Store(":memory:")
    fake = TimeoutTms()
    conv = state.new("NDR-TIMEOUT", "AWB-TIMEOUT", "NDR-TIMEOUT",
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone="917003731779",
                     payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)
    conv, _ = flow.handle(conv, "kal shaam bhej do", AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "haan sahi hai", AT, st, fake, TODAY)
    st.save(conv, AT)
    return conv, messages, st, fake


def test_a_timeout_is_one_attempt(run):
    conv, messages, st, fake = run
    assert fake.calls == 1, "a timeout is not a reason to try again"
    assert fake.landed == 0
    assert len(st.recent_writes(50)) == 1


def test_a_timeout_is_never_reported_to_the_customer_as_booked(run):
    conv, messages, st, fake = run
    assert messages
    assert "book" not in messages[0].lower()
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert st.recent_writes(50)[0]["status"] == "unknown"


def test_the_person_retrying_by_hand_books_once(run):
    """The retry the desk makes is safe because of the key: the same key twice
    is one booking, and the key the person has is the key in the ledger."""
    conv, messages, st, fake = run
    key = st.recent_writes(50)[0]["key"]
    same = [entry["key"] for entry in conv["timeline"]
            if entry.get("event") == "write_attempted"]
    assert same and same[-1] == key

    after = DedupeTms()
    payload = {"date": "2026-12-24", "slot": "evening",
               "note": "customer confirmed on chat"}
    after.reattempt("AWB-TIMEOUT", payload, key)
    after.reattempt("AWB-TIMEOUT", payload, key)
    assert len(after.bookings) == 1, "two retries, one booking"


def test_the_conversation_is_on_the_queue_with_its_key(run):
    from app import extras
    conv, messages, st, fake = run
    queue = extras.desk_queue(st.recent(50), st.recent_writes(50))
    assert [item["id"] for item in queue] == ["NDR-TIMEOUT"]
