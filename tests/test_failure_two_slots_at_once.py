"""Case 3: two re-attempt requests at the same moment, with different slots.

Two messages asking for different slots must not become two bookings. The
idempotency key is derived from the request, so two different slots are two
different keys: the key cannot be what stops the second one. What stops it is
that a conversation that has written does not write again.

Both orders are tested, because a retrying sender and a customer changing their
mind look identical from here: one after the other, and genuinely at the same
instant.
"""
import datetime as dt
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)
TOMORROW = "2026-12-24"
DAY_AFTER = "2026-12-26"


class BookingTms:
    """Accepts every write and remembers the key, so a second booking is a
    second entry."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, *args):
        with self.lock:
            self.calls.append((name, args[-1]))
        return tms.Result(200, {"ok": True}, 1, True)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt", awb, payload, key)

    def address(self, awb, payload, key):
        return self._write("address", awb, payload, key)

    def payment_mode(self, awb, payload, key):
        return self._write("prepaid", awb, payload, key)

    def rto(self, awb, payload, key):
        return self._write("rto", awb, payload, key)

    def opt_out(self, awb, key):
        return self._write("opt_out", awb, key)


@pytest.fixture
def go(monkeypatch):
    from app import extract, store as store_module

    st = store_module.Store(":memory:")
    fake = BookingTms()

    def classify(text, today, language="en", **kw):
        if "parso" in text:
            return {"intent": "reattempt",
                    "slots": {"date": DAY_AFTER, "slot": "morning"}}
        return {"intent": "reattempt",
                "slots": {"date": TOMORROW, "slot": "evening"}}

    monkeypatch.setattr(extract, "classify", classify)

    conv = state.new("NDR-TWO-SLOTS", "AWB-TWO-SLOTS", "NDR-TWO-SLOTS",
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone="917003731779",
                     payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)

    def send(text, conversation=None):
        current = st.load("NDR-TWO-SLOTS") if conversation is None else conversation
        updated, messages = flow.handle(current, text, AT, st, fake, TODAY)
        st.save(updated, AT)
        return updated, messages

    return st, fake, send


def test_a_second_different_slot_after_the_write_books_nothing_more(go):
    st, fake, send = go
    send("kal shaam bhej do")
    send("haan sahi hai")
    assert len(fake.calls) == 1

    # The customer changes the slot after it is booked. That is a second
    # booking if the machine writes again, and one write is the whole point.
    send("parso subah kar do")
    send("haan sahi hai")
    assert len(fake.calls) == 1, "a second slot must not become a second booking"
    assert len(st.recent_writes(50)) == 1


def test_two_different_requests_in_flight_book_once(go):
    st, fake, send = go
    barrier = threading.Barrier(2)

    def ask(text):
        barrier.wait()
        conv, messages = flow.handle(st.load("NDR-TWO-SLOTS"), text, AT, st, fake,
                                     TODAY)
        st.save(conv, AT)

    threads = [threading.Thread(target=ask, args=(t,))
               for t in ("kal shaam bhej do", "parso subah kar do")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # Neither has written yet: both are still being read back.
    assert len(fake.calls) == 0

    conv = st.load("NDR-TWO-SLOTS")
    conv, messages = flow.handle(conv, "haan sahi hai", AT, st, fake, TODAY)
    st.save(conv, AT)
    conv, messages = flow.handle(conv, "haan sahi hai", AT, st, fake, TODAY)
    st.save(conv, AT)

    assert len(fake.calls) == 1, "one booking, whatever arrived at once"


def test_the_two_bookings_would_have_had_different_keys():
    """The reason the key cannot be the protection here: two slots, two keys.
    If this ever stops being true, the test above stops proving anything."""
    from app import store as store_module

    one = store_module.make_key("AWB-TWO-SLOTS", "reattempt",
                                {"date": TOMORROW, "slot": "evening",
                                 "note": "customer confirmed on chat"})
    two = store_module.make_key("AWB-TWO-SLOTS", "reattempt",
                                {"date": DAY_AFTER, "slot": "morning",
                                 "note": "customer confirmed on chat"})
    assert one != two
