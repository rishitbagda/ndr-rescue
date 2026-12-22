"""A whole conversation, end to end, with the model and the TMS stubbed out.

This is the test that proves the wiring: one NDR row in, the right message out,
and exactly one write to the delivery system with one idempotency key.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, store, tms

TODAY = dt.date(2026, 12, 22)
AT = "2026-12-22T12:00:00+05:30"

NDR = {
    "ndr_id": "NDRSAMPLE00001",
    "awb": "DLVSAMPLE100000",
    "brand": "Wakefit",
    "reason_code": "CUSTOMER_NOT_REACHABLE",
    "cod_amount": 399,
    "customer": {"name": "Kavya", "phone": "9167021521", "preferred_language": None},
    "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
}


class FakeTms:
    def __init__(self, status=200, known=True):
        self.calls = []
        self.status = status
        self.known = known
        self.serviceable_answer = None

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        if self.serviceable_answer is not None:
            return self.serviceable_answer
        return tms.Result(200, {"pincode": pincode, "valid": True,
                                "serviceable": pincode != "110001"}, 1, True)

    def _write(self, name, awb, payload, key):
        self.calls.append((name, awb, payload, key))
        return tms.Result(self.status, {"ok": self.status == 200}, 1, self.known)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt", awb, payload, key)

    def address(self, awb, payload, key):
        return self._write("address", awb, payload, key)

    def payment_mode(self, awb, payload, key):
        return self._write("payment-mode", awb, payload, key)

    def rto(self, awb, payload, key):
        return self._write("rto", awb, payload, key)

    def opt_out(self, awb, key):
        return self._write("opt-out", awb, {}, key)


@pytest.fixture
def st():
    s = store.Store()
    yield s
    s.close()


def say(monkeypatch, intent, slots=None):
    monkeypatch.setattr(
        flow.extract, "classify",
        lambda text, today, language="en", **kw: {"intent": intent, "slots": slots or {}},
    )


def test_happy_path_books_one_reattempt(monkeypatch, st):
    fake = FakeTms()
    conv, messages = flow.start(NDR, AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    assert "Wakefit" in messages[0]

    say(monkeypatch, "reattempt", {"date": "2026-12-24", "slot": "evening"})
    conv, messages = flow.handle(conv, "parso shaam theek hai", AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    # A customer is read back a date they can read, not an ISO string.
    assert "24 December" in messages[0]
    assert "2026-12-24" not in messages[0]
    assert "shaam" in messages[0]

    conv, messages = flow.handle(conv, "Haan sahi hai", AT, st, fake, TODAY)
    assert conv["state"] == state.REATTEMPT
    assert len(fake.calls) == 1
    name, awb, payload, key = fake.calls[0]
    assert name == "reattempt"
    assert payload["date"] == "2026-12-24"
    assert payload["slot"] == "evening"
    assert len(key) == 32


def test_a_second_yes_does_not_book_twice(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "reattempt", {"date": "2026-12-24", "slot": "evening"})
    conv, _ = flow.handle(conv, "kal shaam", AT, st, fake, TODAY)
    conv, _ = flow.handle(conv, "haan", AT, st, fake, TODAY)
    assert conv["state"] == state.REATTEMPT

    # The customer says yes again; the conversation is closed.
    conv, messages = flow.handle(conv, "haan", AT, st, fake, TODAY)
    assert messages == []
    assert len(fake.calls) == 1


def test_stop_writes_opt_out_and_suppresses(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "STOP", AT, st, fake, TODAY)
    assert conv["state"] == state.OPT_OUT
    assert fake.calls[0][0] == "opt-out"
    assert messages and messages[0]
    # The customer is suppressed, so a second NDR for them sends nothing.
    assert st.is_suppressed("9167021521")


def test_money_ask_writes_nothing(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "discount do to le lunga", AT, st, fake, TODAY)
    assert conv["state"] == state.NO_PROMISE
    assert fake.calls == []
    assert "discount" in messages[0].lower()


def test_abuse_writes_nothing(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, _ = flow.handle(conv, "you people are useless idiots", AT, st, fake, TODAY)
    assert conv["state"] == state.CLOSE_POLITELY
    assert fake.calls == []


def test_unknown_tms_response_never_says_done(monkeypatch, st):
    fake = FakeTms(status=None, known=False)
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "reattempt", {"date": "2026-12-24", "slot": "evening"})
    conv, _ = flow.handle(conv, "kal shaam", AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "haan", AT, st, fake, TODAY)
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert messages and messages[0]
    # It must not read as a confirmation. "booked" is the word that would lie.
    assert "book" not in messages[0].lower()


def test_five_digit_pincode_is_asked_again(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "address_update",
        {"house": "Flat 302", "landmark": "SBI ATM", "pincode": "56003"})
    conv, messages = flow.handle(conv, "address galat hai", AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    assert "6" in messages[0]
    assert fake.calls == []


def test_suppressed_customer_gets_nothing(st):
    fake = FakeTms()
    st.suppress("9167021521", "earlier opt-out", AT)
    conv, messages = flow.start(NDR, AT, st, fake, TODAY)
    assert messages == []
    assert conv["state"] == state.SUPPRESSED


def test_unserviceable_pincode_is_asked_again(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "address_update",
        {"house": "Flat 302", "landmark": "SBI ATM", "pincode": "110001"})
    conv, messages = flow.handle(conv, "naya address", AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    assert "pincode" in conv["slots"] or "pincode" not in conv["slots"]
    assert "110001" not in str(conv["slots"].get("pincode", ""))
    assert fake.calls == []


def test_serviceable_pincode_reaches_the_readback(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "address_update",
        {"house": "Flat 302", "landmark": "SBI ATM", "pincode": "560038"})
    conv, messages = flow.handle(conv, "naya address", AT, st, fake, TODAY)
    assert conv["awaiting_confirm"] is True
    assert "560038" in messages[0]


def test_unknown_serviceability_hands_off_rather_than_guessing(monkeypatch, st):
    fake = FakeTms()
    fake.serviceable_answer = tms.Result(None, None, 5, known=False)
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "address_update",
        {"house": "Flat 302", "landmark": "SBI ATM", "pincode": "560038"})
    conv, _ = flow.handle(conv, "naya address", AT, st, fake, TODAY)
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert fake.calls == []


def test_a_redirect_can_still_resolve_later(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "redirect")
    conv, _ = flow.handle(conv, "aaj match kaun jeeta", AT, st, fake, TODAY)
    assert conv["state"] == state.REDIRECT
    assert fake.calls == []

    # The customer comes back to the parcel.
    say(monkeypatch, "reattempt", {"date": "2026-12-24", "slot": "evening"})
    conv, _ = flow.handle(conv, "kal shaam bhej do", AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    conv, _ = flow.handle(conv, "haan", AT, st, fake, TODAY)
    assert conv["state"] == state.REATTEMPT
    assert len(fake.calls) == 1


def test_a_refused_promise_can_still_resolve_later(monkeypatch, st):
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "no_promise")
    conv, _ = flow.handle(conv, "discount do", AT, st, fake, TODAY)
    assert conv["state"] == state.NO_PROMISE

    say(monkeypatch, "rto")
    conv, _ = flow.handle(conv, "theek hai wapas kar do", AT, st, fake, TODAY)
    assert conv["awaiting_confirm"] is True
    assert fake.calls == []

    conv, _ = flow.handle(conv, "haan sahi hai", AT, st, fake, TODAY)
    assert conv["state"] == state.RTO
    assert fake.calls[0][0] == "rto"


def test_stop_works_in_the_middle_of_collecting_an_address(monkeypatch, st):
    """The customer can change their mind halfway through a slot fill."""
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "address_update", {"house": "Flat 302"})
    conv, _ = flow.handle(conv, "flat 302", AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY

    conv, _ = flow.handle(conv, "STOP", AT, st, fake, TODAY)
    assert conv["state"] == state.OPT_OUT
    assert fake.calls[0][0] == "opt-out"


def test_a_refusal_gets_one_clarifying_turn_before_a_return(monkeypatch, st):
    """Every gold refusal is two turns, the second a confirmation."""
    fake = FakeTms()
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    say(monkeypatch, "rto")
    conv, messages = flow.handle(conv, "I never ordered this. Cancel it.",
                                 AT, st, fake, TODAY)
    assert conv["state"] == state.AWAITING_REPLY
    assert messages and messages[0]
    assert fake.calls == []

    conv, _ = flow.handle(conv, "Yes, correct", AT, st, fake, TODAY)
    assert conv["state"] == state.RTO
    assert fake.calls[0][0] == "rto"


ADDRESS_NDR = dict(NDR, reason_code="ADDRESS_ISSUE")


def test_an_address_turn_never_reaches_the_model(monkeypatch, st):
    """The brief makes this legal, so it is asserted rather than described."""
    fake = FakeTms()
    conv, _ = flow.start(ADDRESS_NDR, AT, st, fake, TODAY)
    say(monkeypatch, "address_update", {})

    calls = []
    real = flow.extract.classify

    def watched(text, today, language="en", **kw):
        calls.append(text)
        return real(text, today, language, **kw)

    monkeypatch.setattr(flow.extract, "classify", watched)
    conv, messages = flow.handle(
        conv, "The address is wrong. Flat 302, Shanti Apartments, Sector 21, "
              "near SBI ATM, pincode 560038", AT, st, fake, TODAY)

    # The reason code says an address is expected, so the model is not called
    # at all: not even to work out that this is an address.
    assert calls == []
    assert conv["slots"]["pincode"] == "560038"
    assert "SBI ATM" in conv["slots"]["landmark"]
    assert "Flat 302" in conv["slots"]["house"]

    calls.clear()
    conv, messages = flow.handle(conv, "Haan sahi hai", AT, st, fake, TODAY)
    assert calls == [], "the confirmation turn went to the model"
    assert fake.calls and fake.calls[0][0] == "address"
