"""The read-back that was answered with "no" while the conversation was in CLASSIFY.

Found by the internal second held-out set: three conversations raised
IllegalTransition, 'reask' is not legal in CLASSIFY, and the whole evaluation
aborted on the first one. The read-back for a return is asked from CLASSIFY, so
the next message arrives in CLASSIFY, and a "no" there took the reask path that
only CONFIRM and AWAITING_REPLY allow.

Two things are tested. The legal move out of CLASSIFY asks again instead of
raising, and anything else the machine does not allow becomes a hand-off: the
customer is on the other end of the thread, so an illegal move must never reach
them as a failed request.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, tms

AT = "2026-12-25T10:00:00+05:30"
TODAY = dt.date(2026, 12, 25)


class RecordingTms:
    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"valid": True, "serviceable": True}, 1, True)

    def _write(self, name):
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

    # Every message reads as a refusal, which is what puts the conversation on
    # the clarifying read-back where the crash was found.
    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "rto", "slots": {}})

    st = store_module.Store(":memory:")
    fake = RecordingTms()
    conv = state.new("NDR-REASK", "AWB-REASK", "NDR-REASK", "CUSTOMER_REFUSED",
                     "hinglish", phone="917003731779", payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)

    def send(text):
        current = st.load("NDR-REASK")
        current, messages = flow.handle(current, text, AT, st, fake, TODAY)
        st.save(current, AT)
        return current, messages

    return st, fake, send


# The three conversations from the internal set, turn for turn.
CRASHES = [
    ["bhai cancel kar do", "mujhe nahi chahiye ab mood nahi hai"],
    ["मैंने ऑर्डर कैंसिल कर दिया था, वापस भेज दो", "मुझे नहीं चाहिए पार्सल, RTO कर दो"],
    ["Kal subah delivery ho sakti hai?", "Sunday ko bhejo",
     "Achha Sunday nahi toh kal 23rd subah bhej do", "Ok done subah bhej do"],
]


@pytest.mark.parametrize("turns", CRASHES)
def test_the_three_conversations_no_longer_raise(go, turns):
    st, fake, send = go
    conv = None
    for turn in turns:
        conv, messages = send(turn)   # this raised IllegalTransition
    assert conv["state"] in (state.AWAITING_REPLY, state.CLASSIFY,
                             state.REMINDER_SENT, state.HUMAN_TAKEOVER)
    assert fake.calls == [], "a refusal nobody confirmed must not write"


def test_a_no_after_a_read_back_asks_again_instead_of_dying(go):
    st, fake, send = go
    conv, messages = send("bhai cancel kar do")
    assert conv.get("awaiting_confirm") is True

    conv, messages = send("mujhe nahi chahiye ab mood nahi hai")
    assert messages, "the customer is asked again, not left with silence"
    assert conv["state"] == state.AWAITING_REPLY
    assert conv.get("awaiting_confirm") is False
    assert fake.calls == []


def test_an_illegal_move_hands_off_instead_of_raising(go, monkeypatch):
    st, fake, send = go

    def explode(*args, **kwargs):
        raise state.IllegalTransition("'reask' is not legal in CLASSIFY")

    monkeypatch.setattr(flow, "_handle", explode)
    conv, messages = send("mujhe nahi chahiye ab mood nahi hai")

    assert conv["state"] == state.HUMAN_TAKEOVER, "a person holds the thread"
    assert conv.get("needs_person") is True
    assert messages, "the customer is not left with silence"
    assert fake.calls == []
    assert "illegal move" in conv["turns"][-1]["note"]
