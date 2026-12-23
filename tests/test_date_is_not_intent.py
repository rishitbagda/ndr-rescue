"""A date word is not a delivery request.

"आज मैच कौन जीता?" contains the word for today. The keyword baseline reads that
as a reattempt, and the machine used to ask the customer which delivery slot
they wanted in answer to a cricket question. That is a machinery bug, not a
classifier one: whatever an extractor returns, a lone date must not become a
re-attempt.

The other half matters as much: when the machine has just asked which day, a
bare "aaj" is exactly the answer it is waiting for.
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
    "ndr_id": "NDRDATE00001",
    "awb": "DLVDATE100000",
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


def says(monkeypatch, intent, slots):
    monkeypatch.setattr(extract, "classify",
                        lambda *args, **kwargs: {"intent": intent, "slots": slots})


def test_a_cricket_question_does_not_become_a_reattempt(monkeypatch, st, fake):
    says(monkeypatch, "reattempt", {"date": TODAY.isoformat()})
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "आज मैच कौन जीता?", AT, st, fake, TODAY)

    assert messages == [reply.render("clarify", conv["language"])]
    assert messages != [reply.render("ask_slot", conv["language"])]
    assert conv["state"] == state.AWAITING_REPLY
    assert conv["clarified"] is True
    assert conv["slots"] == {}, "the stray date must not stay in the conversation"
    assert fake.calls == []


def test_a_bare_today_answers_the_date_question(monkeypatch, st, fake):
    says(monkeypatch, "reattempt", {"slot": "evening"})
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "shaam", AT, st, fake, TODAY)
    assert conv["asked"] == "ask_date"
    assert messages == [reply.render("ask_date", conv["language"])]

    says(monkeypatch, "reattempt", {"date": TODAY.isoformat()})
    conv, messages = flow.handle(conv, "aaj", AT, st, fake, TODAY)
    assert conv["slots"]["date"] == TODAY.isoformat()
    assert conv["awaiting_confirm"] is True
    assert messages == [flow.readback(conv)]


def test_a_date_and_a_slot_together_are_a_request(monkeypatch, st, fake):
    says(monkeypatch, "reattempt", {"date": TODAY.isoformat(), "slot": "evening"})
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "kal shaam bhej do", AT, st, fake, TODAY)
    assert conv["awaiting_confirm"] is True
    assert messages == [flow.readback(conv)]


def test_a_slot_on_its_own_is_a_delivery_word(monkeypatch, st, fake):
    says(monkeypatch, "reattempt", {"slot": "morning"})
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "subah", AT, st, fake, TODAY)
    assert conv["asked"] == "ask_date"
    assert messages == [reply.render("ask_date", conv["language"])]
