"""An opt-out is a write, so the STOP guard decides it, not the model.

Found by the live run on the held-out set: "बंद करो यह बकवास, बार-बार मैसेज क्यों?"
is a complaint, the model read it as opt_out, and the code wrote an opt-out to
the delivery system and suppressed the number. The guard had not fired, and the
model's word was enough on its own.

Both ways of being wrong here are expensive: a write silences a real customer,
and closing politely leaves a real STOP on the list. So a model opt-out the
guard does not corroborate goes to a person.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import extract, flow, state, store as store_module, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)


class StubTms:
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
def reading(monkeypatch):
    """What the model says, and nothing else: the guards still run first."""
    def install(intent, slots=None):
        monkeypatch.setattr(extract, "classify",
                            lambda text, today, language="en", **kw: {
                                "intent": intent, "slots": slots or {}})
    return install


def conversation(phone="917003731779"):
    conv = state.new("NDR-STOP", "AWB-STOP", "NDR-STOP", "CUSTOMER_NOT_REACHABLE",
                     "hi", phone=phone)
    conv["state"] = state.AWAITING_REPLY
    return conv


def test_a_model_opt_out_the_guard_did_not_see_goes_to_a_person(reading):
    st = store_module.Store(":memory:")
    fake = StubTms()
    reading("opt_out")
    conv, messages = flow.handle(conversation(),
                                 "बंद करो यह बकवास, बार-बार मैसेज क्यों?",
                                 AT, st, fake, TODAY)

    assert conv["state"] == state.HUMAN_TAKEOVER
    assert fake.calls == []
    assert st.recent_writes() == []
    assert not st.is_suppressed("917003731779")
    assert messages, "the customer still gets an answer"
    assert conv["timeline"][-1]["why"] == (
        "the model read an opt-out the STOP guard did not")
    st.close()


def test_a_real_stop_still_writes_the_opt_out_whatever_the_model_says(reading):
    st = store_module.Store(":memory:")
    fake = StubTms()
    reading("unknown")  # the guard, not the model, has to carry this
    conv, messages = flow.handle(conversation(), "STOP", AT, st, fake, TODAY)

    assert conv["state"] == state.OPT_OUT
    assert fake.calls == ["opt_out"]
    assert st.is_suppressed("917003731779")
    st.close()


def test_an_abuse_close_is_not_affected(reading):
    st = store_module.Store(":memory:")
    fake = StubTms()
    reading("close_politely")
    conv, messages = flow.handle(conversation(), "you people are useless",
                                 AT, st, fake, TODAY)
    assert conv["state"] == state.CLOSE_POLITELY
    assert fake.calls == []
    st.close()
