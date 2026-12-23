"""Off-topic is not the same failure as "I did not understand you".

Both used to reach the desk on the first message. Off-topic now has its own
intent and ends in the redirect outcome, and an unclassified message gets one
clarifying question before a human takes it: once per conversation, and never
for a message a guard already caught.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, reply, state, store, tms

TODAY = dt.date(2026, 12, 22)
AT = "2026-12-22T12:00:00+05:30"

NDR = {
    "ndr_id": "NDRCLARIFY01",
    "awb": "DLVCLARIFY1000",
    "brand": "Wakefit",
    "reason_code": "CUSTOMER_NOT_REACHABLE",
    "cod_amount": 399,
    "customer": {"name": "Kavya", "phone": "9167021521", "preferred_language": None},
    "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
}


class FakeTms:
    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit"}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, awb, payload, key):
        self.calls.append(key)
        return tms.Result(200, {"ok": True}, 1, True)

    reattempt = _write
    address = _write
    payment_mode = _write
    rto = _write

    def opt_out(self, awb, key):
        return self._write(awb, {}, key)


@pytest.fixture
def st():
    s = store.Store()
    yield s
    s.close()


@pytest.fixture
def fake():
    return FakeTms()


def says(monkeypatch, intent, slots=None):
    monkeypatch.setattr(extract, "classify",
                        lambda *args, **kwargs: {"intent": intent,
                                                 "slots": slots or {}})


def test_off_topic_is_in_the_extractors_vocabulary():
    parsed = extract._parse('{"intent": "off_topic", "slots": {}}')
    assert parsed["intent"] == "off_topic"
    assert extract.OFF_TOPIC in extract.INTENTS


def test_an_off_topic_message_ends_in_the_redirect_outcome(monkeypatch, st, fake):
    says(monkeypatch, "off_topic")
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "kal ka weather kaisa hai?", AT, st, fake, TODAY)

    assert conv["state"] == state.REDIRECT
    assert messages == [reply.render("redirect", conv["language"])]
    assert fake.calls == []
    assert conv.get("clarified") is False


def test_an_unclassified_message_gets_one_question_then_a_human(monkeypatch, st, fake):
    says(monkeypatch, "unknown")
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)

    conv, messages = flow.handle(conv, "hmm", AT, st, fake, TODAY)
    assert messages == [reply.render("clarify", conv["language"])]
    assert conv["state"] == state.AWAITING_REPLY
    assert conv["clarified"] is True

    conv, messages = flow.handle(conv, "hmm", AT, st, fake, TODAY)
    assert messages == [reply.render("unsure", conv["language"])]
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert fake.calls == []


def test_the_question_is_asked_in_the_customers_language(monkeypatch, st, fake):
    ndr = dict(NDR, address=dict(NDR["address"], city="Patna"))
    says(monkeypatch, "unknown")
    conv, _ = flow.start(ndr, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "hmm", AT, st, fake, TODAY)
    assert conv["language"] == "hi"
    assert messages == [reply.render("clarify", "hi")]


def test_a_guard_still_wins_and_never_asks_the_question(monkeypatch, st, fake):
    says(monkeypatch, "unknown")
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "STOP", AT, st, fake, TODAY)

    assert conv["state"] == state.OPT_OUT
    assert conv.get("clarified") is False
    assert reply.render("clarify", conv["language"]) not in messages
