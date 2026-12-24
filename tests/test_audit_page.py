"""The audit page: one conversation, turn by turn, from what was saved.

The page is the answer to "what did the machine actually do here", so the test
that matters is that every part of a turn is on it: what the customer said, what
the machine read, which guard fired, the state it moved between, and the write
with its key and the answer that came back.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, state, tms

TODAY = dt.date(2026, 12, 22)
AT = "2026-12-22T12:00:00+05:30"

NDR = {
    "ndr_id": "NDRAUDIT0001",
    "awb": "DLVAUDIT10000",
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
        return tms.Result(200, {"ok": True, "booked": "2026-12-23"}, 1, True)

    reattempt = _write
    address = _write
    payment_mode = _write
    rto = _write

    def opt_out(self, awb, key):
        return self._write(awb, {}, key)


@pytest.fixture
def fake():
    return FakeTms()


def a_conversation(st, fake, monkeypatch, turns=("kal shaam bhej do", "haan sahi hai")):
    answers = iter([{"intent": "reattempt", "slots": {"date": (TODAY + dt.timedelta(days=1)).isoformat(),
                                                     "slot": "evening"}}] * 4)
    monkeypatch.setattr(extract, "classify", lambda *a, **k: next(answers))
    conv, _ = flow.start(NDR, AT, st, fake, TODAY)
    for text in turns:
        conv, _ = flow.handle(conv, text, AT, st, fake, TODAY)
    return conv


def test_the_page_shows_every_turn_and_the_write(client, fake, monkeypatch):
    api, st = client
    conv = a_conversation(st, fake, monkeypatch)

    response = api.get(f"/conversations/{conv['conversation_id']}")
    assert response.status_code == 200
    body = response.text
    assert conv["conversation_id"] in body
    assert "kal shaam bhej do" in body          # what the customer said
    assert "haan sahi hai" in body
    assert "reattempt" in body                  # what the machine read
    assert "evening" in body
    assert "AWAITING_REPLY" in body             # a state it moved between
    assert "WRITE_RECONCILED" in body
    assert "reattempt" in body and "done" in body   # the write and its status
    assert "booked" in body                     # what came back
    key = fake.calls[-1]
    assert key in body                          # the idempotency key


def test_a_guard_shows_which_one_fired(client, fake, monkeypatch):
    api, st = client
    conv = a_conversation(st, fake, monkeypatch, turns=("STOP",))
    body = api.get(f"/conversations/{conv['conversation_id']}").text
    assert "guard: stop" in body
    assert "opt_out" in body


def test_an_unknown_conversation_is_404(client):
    api, _ = client
    response = api.get("/conversations/NOT-A-CONVERSATION")
    assert response.status_code == 404
    assert "No such conversation" in response.text


def test_an_address_turn_is_hidden_until_the_desk_asks(client, fake, monkeypatch):
    api, st = client
    conv = state.new("NDR-ADDRESS", "AWB-ADDRESS", "NDR-ADDRESS", "ADDRESS_ISSUE",
                     "hinglish", phone="9167021521", brand="Wakefit")
    conv["turns"] = [{"at": AT, "customer": "Flat 302, Green Park, near the temple, 110016",
                      "replies": ["ok"], "intent": "address_update",
                      "slots": {"house": "Flat 302", "landmark": "Green Park",
                                "pincode": "110016"},
                      "guard": None, "note": "read here, never sent to the model",
                      "from": "COLLECT", "to": "AWAITING_REPLY"}]
    st.save(conv, AT)

    body = api.get("/conversations/NDR-ADDRESS").text
    assert "Green Park" not in body
    assert "[address message, not shown]" in body
    assert "[address]" in body

    monkeypatch.setenv("DESK_KEY", "a-desk-key")
    desk_body = api.get("/conversations/NDR-ADDRESS", params={"key": "a-desk-key"}).text
    assert "Green Park" in desk_body


def test_a_conversation_stored_before_turns_says_so(client):
    api, st = client
    conv = state.new("NDR-OLD-ONE", "AWB-OLD", "NDR-OLD-ONE", "ADDRESS_ISSUE", "en")
    conv.pop("turns")
    st.save(conv, AT)
    body = api.get("/conversations/NDR-OLD-ONE").text
    assert "stored before each turn was recorded" in body


def test_the_list_links_to_the_audit_page(client, fake, monkeypatch):
    api, st = client
    conv = a_conversation(st, fake, monkeypatch)
    body = api.get("/conversations").text
    assert f'/conversations/{conv["conversation_id"]}' in body
