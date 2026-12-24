"""Case 11: a message that arrives late, or out of order.

Two phones and a retrying network deliver in the order the network feels like.
The dangerous orders are the ones where a message arrives after the question it
answered has already been replaced: a yes that arrives before the request it
belongs to, and a yes that arrives after the booking is already made.

Neither may produce a write the customer did not make. The machine's protection
is that a write needs a read-back and a yes in that order, and that a finished
conversation does not write again.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)


class CountingTms:
    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, *args):
        self.calls.append(name)
        return tms.Result(200, {"ok": True}, 1, True)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt")

    def address(self, awb, payload, key):
        return self._write("address")

    def payment_mode(self, awb, payload, key):
        return self._write("payment_mode")

    def rto(self, awb, payload, key):
        return self._write("rto")

    def opt_out(self, awb, key):
        return self._write("opt_out")


@pytest.fixture
def go(monkeypatch):
    from app import extract, store as store_module

    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": "2026-12-24", "slot": "evening"}})

    st = store_module.Store(":memory:")
    fake = CountingTms()
    conv = state.new("NDR-LATE", "AWB-LATE", "NDR-LATE", "CUSTOMER_NOT_REACHABLE",
                     "hinglish", phone="917003731779", payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)

    def send(text):
        current = st.load("NDR-LATE")
        current, messages = flow.handle(current, text, AT, st, fake, TODAY)
        st.save(current, AT)
        return current, messages

    return st, fake, send


def test_a_yes_that_arrives_before_the_request_writes_nothing(go):
    st, fake, send = go
    conv, messages = send("haan sahi hai")
    assert fake.calls == []
    assert messages, "the machine asks rather than acts on a bare yes"
    assert conv["state"] != state.HUMAN_TAKEOVER

    conv, messages = send("kal shaam bhej do")
    assert fake.calls == [], "a request is read back before anything is booked"
    assert conv["awaiting_confirm"] is True


def test_the_yes_that_follows_the_readback_is_what_writes(go):
    st, fake, send = go
    send("kal shaam bhej do")
    assert fake.calls == []
    conv, messages = send("haan sahi hai")
    assert fake.calls == ["reattempt"]
    assert conv["state"] == state.REATTEMPT


def test_a_late_yes_after_the_booking_does_not_book_again(go):
    st, fake, send = go
    send("kal shaam bhej do")
    send("haan sahi hai")
    assert fake.calls == ["reattempt"]

    conv, messages = send("haan sahi hai")
    assert fake.calls == ["reattempt"], "a duplicate yes is not a second booking"
    assert conv["state"] == state.REATTEMPT
    assert len(st.recent_writes(50)) == 1


def test_a_late_message_is_not_answered_with_a_promise(go):
    """Whatever the machine does with a message that arrives after the booking,
    it may not claim a new booking in reply."""
    st, fake, send = go
    send("kal shaam bhej do")
    send("haan sahi hai")
    conv, messages = send("parso subah bhej do")
    assert all("book" not in message.lower() for message in messages)
    assert fake.calls == ["reattempt"]
