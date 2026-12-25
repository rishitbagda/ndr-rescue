"""Address text never reaches the model.

README, ARCHITECTURE and the walkthrough all say an address never reaches a
model, and the client's legal constraint says no customer address in a
third-party AI log. The code only held that when the message carried a cue word
or a six-digit run: "12 MG Road Bengaluru", on an ADDRESS_ISSUE shipment, went to
Gemini as a slot.

The rule is now the other way round. While an address is expected, nothing in
the turn is sent anywhere: a refusal is read here, an address is parsed here, and
a message with no house number in it gets a question. These tests prove the model
is not called, not that it answers well.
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

    seen = []

    def classify(text, today, language="en", **kwargs):
        seen.append(text)
        return {"intent": "reattempt",
                "slots": {"date": "2026-12-26", "slot": "evening"}}

    monkeypatch.setattr(extract, "classify", classify)
    store = store_module.Store(":memory:")
    fake = RecordingTms()

    def send(reason_code, text):
        conv = state.new(f"NDR-{reason_code}", "AWB-ADDR", f"NDR-{reason_code}",
                         reason_code, "en", phone="917003731779",
                         payment_mode="COD")
        conv["state"] = state.AWAITING_REPLY
        store.save(conv, AT)
        conv, messages = flow.handle(conv, text, AT, store, fake, TODAY)
        store.save(conv, AT)
        return conv, messages

    return seen, store, fake, send


def test_a_bare_address_with_no_cue_word_never_reaches_the_model(go):
    seen, store, fake, send = go
    conv, messages = send("ADDRESS_ISSUE", "12 MG Road Bengaluru")

    assert seen == [], "the address was not sent to a model"
    assert messages, "the customer is asked for the rest, not left in silence"
    assert conv["turns"][-1]["note"].startswith("read here")
    assert fake.calls == [], "nothing was written from a partial address"


def test_a_landmark_alone_gets_a_question_not_a_guess(go):
    seen, store, fake, send = go
    conv, messages = send("ADDRESS_ISSUE", "near Ganesh temple")

    assert seen == []
    assert "house" in conv["turns"][-1]["note"] or conv.get("asked") == "ask_address"
    assert fake.calls == []


def test_a_refusal_inside_an_address_turn_is_read_here(go):
    seen, store, fake, send = go
    conv, messages = send("ADDRESS_ISSUE", "mujhe nahi chahiye, cancel kar do")

    assert seen == [], "no model saw the message"
    assert conv.get("awaiting_confirm") is True
    assert conv.get("intent") == state.RTO
    assert fake.calls == [], "a return needs its confirmation first"


def test_a_complete_address_is_read_here_and_read_back(go):
    seen, store, fake, send = go
    conv, messages = send(
        "ADDRESS_ISSUE",
        "Flat 302, Green Glen Layout, near Bellandur lake, 560103")

    assert seen == []
    assert conv["slots"].get("pincode") == "560103"
    assert messages, "the address is read back for confirmation"


def test_the_same_text_in_another_conversation_still_reaches_the_model(go):
    """The rule is about address turns, not about turning the model off."""
    seen, store, fake, send = go
    conv, messages = send("CUSTOMER_NOT_REACHABLE", "12 MG Road Bengaluru")

    assert seen == ["12 MG Road Bengaluru"], "a non-address turn still uses the reader"
