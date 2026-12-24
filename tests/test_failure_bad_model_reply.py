"""Case 4: the model reply is malformed, empty, or late.

The model is the one part of this system that can be wrong in a way nobody
planned for, so the rule is that it can never crash a turn and never cause a
write. A reply the code cannot read is `unknown`, `unknown` asks one clarifying
question and then hands over, and the customer is answered either way.

The tests stub the classifier, because what is being tested is what the flow does
with a bad reply, not whether a provider returns one.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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


def conversation():
    conv = state.new("NDR-BAD", "AWB-BAD", "NDR-BAD", "CUSTOMER_NOT_REACHABLE",
                     "hinglish", phone="917003731779")
    conv["state"] = state.AWAITING_REPLY
    return conv


@pytest.fixture
def go(monkeypatch):
    def run(classify):
        monkeypatch.setattr(extract, "classify", classify)
        st = store_module.Store(":memory:")
        fake = StubTms()
        conv, messages = flow.handle(conversation(), "kal shaam bhej do", AT, st,
                                     fake, TODAY)
        return conv, messages, st, fake
    return run


def test_a_classifier_that_raises_does_not_crash_the_turn(go):
    def boom(*args, **kwargs):
        raise RuntimeError("the model fell over")

    conv, messages, st, fake = go(boom)
    assert conv["state"] == state.AWAITING_REPLY
    assert messages, "the customer is answered"
    assert fake.calls == []
    assert st.recent_writes(50) == []


def test_a_reply_that_is_not_a_dict_is_unknown(go):
    for bad in (None, "reattempt", [], 42):
        conv, messages, st, fake = go(lambda *a, _bad=bad, **k: _bad)
        assert conv["state"] == state.AWAITING_REPLY
        assert messages
        assert fake.calls == []


def test_an_empty_or_missing_intent_is_unknown(go):
    for bad in ({}, {"slots": {}}, {"intent": ""}, {"intent": "book_it"}):
        conv, messages, st, fake = go(lambda *a, _bad=bad, **k: _bad)
        assert conv["state"] == state.AWAITING_REPLY
        assert fake.calls == []


def test_unreadable_twice_hands_over_and_still_answers(go):
    conv, messages, st, fake = go(lambda *a, **k: {"intent": "unknown", "slots": {}})
    conv, messages = flow.handle(conv, "wo purana address hai", AT, st, fake, TODAY)
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert messages, "the handover is still a message to the customer"
    assert fake.calls == []


def test_slots_that_are_not_a_dict_do_not_crash(go):
    conv, messages, st, fake = go(lambda *a, **k: {"intent": "reattempt",
                                                   "slots": "tomorrow"})
    assert conv["state"] == state.AWAITING_REPLY
    assert messages
    assert fake.calls == []
