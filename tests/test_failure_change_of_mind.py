"""Case 12: the customer changes their mind after the write.

The booking is already with the courier. A later message asking for a different
slot is not a new request the machine may act on: acting on it is a second
booking, and the customer would have two. But dropping it is worse than that,
because the customer believes they changed something and nobody has read it.

So: no second write, and the change is on the record for a person. A message
after a STOP is the one exception: silence there is the promise we made.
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
    conv = state.new("NDR-MIND", "AWB-MIND", "NDR-MIND", "CUSTOMER_NOT_REACHABLE",
                     "hinglish", phone="917003731779", payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)

    def send(text):
        current = st.load("NDR-MIND")
        current, messages = flow.handle(current, text, AT, st, fake, TODAY)
        st.save(current, AT)
        return current, messages

    return st, fake, send


def test_a_change_after_the_booking_does_not_book_again(go):
    st, fake, send = go
    send("kal shaam bhej do")
    send("haan sahi hai")
    assert fake.calls == ["reattempt"]

    send("nahi, parso subah kar do")
    send("haan sahi hai")
    assert fake.calls == ["reattempt"], "the booking stands; a second one is a bug"
    assert len(st.recent_writes(50)) == 1


def test_the_change_is_on_the_record_for_a_person(go):
    """Dropping the message is the failure the customer would never find out
    about: they think they changed the slot and the courier arrives anyway."""
    st, fake, send = go
    send("kal shaam bhej do")
    send("haan sahi hai")
    conv, messages = send("nahi, parso subah kar do")

    said = [turn["customer"] for turn in conv.get("turns", [])
            if turn.get("customer")]
    assert "nahi, parso subah kar do" in said, "the change is on the record"
    assert conv.get("needs_person") is True, "and somebody has to see it"


def test_the_desk_queue_shows_it(go):
    from app import extras
    st, fake, send = go
    send("kal shaam bhej do")
    send("haan sahi hai")
    send("nahi, parso subah kar do")

    queue = extras.desk_queue(st.recent(50), st.recent_writes(50))
    assert [item["id"] for item in queue] == ["NDR-MIND"]
    assert "after the booking" in queue[0]["reason"]


def test_a_message_after_a_stop_stays_quiet(go):
    """The one thing silence must survive: someone who asked us to stop."""
    st, fake, send = go
    conv, messages = send("STOP")
    assert conv["state"] == state.OPT_OUT

    conv, messages = send("actually bhej do kal")
    assert messages == [], "an opt-out is not reopened by a later message"
    assert conv["state"] == state.OPT_OUT
    assert conv.get("needs_person") in (None, False)
    assert fake.calls == ["opt_out"]
