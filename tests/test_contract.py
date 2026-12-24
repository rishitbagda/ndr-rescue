"""The contract the organisers' hidden tests replay against.

These are tests of shape, not of behaviour: the two eval endpoints and /health,
their status codes, and the exact keys they answer with. The hidden tests re-run
a conversation and replay failures, so a rename, an extra key or a 409 on a
duplicate would fail the round without any of our own tests noticing. This file
is the tripwire for that, and it is the first thing to look at when a later
change breaks something the brief cares about.

The model and the delivery system are stubbed. Nothing here calls the network.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import tms

NDR = {
    "ndr_id": "NDR-CONTRACT-1",
    "awb": "AWB-CONTRACT-1",
    "brand": "Wakefit",
    "reason_code": "CUSTOMER_NOT_REACHABLE",
    "cod_amount": 399,
    "customer": {"name": "Kavya", "phone": "9167021521", "preferred_language": None},
    "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
}


class FakeTms:
    """The delivery system: one NDR row, and a write that succeeds or fails."""

    def __init__(self, status=200, known=True, has_ndr=True):
        self.status = status
        self.known = known
        self.has_ndr = has_ndr

    def request(self, method, path):
        rows = [NDR] if self.has_ndr else []
        return tms.Result(200, {"data": rows}, 1, True)

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, awb, payload, key):
        return tms.Result(self.status, {"ok": self.status == 200}, 1, self.known)

    def reattempt(self, awb, payload, key):
        return self._write(awb, payload, key)

    def address(self, awb, payload, key):
        return self._write(awb, payload, key)

    def payment_mode(self, awb, payload, key):
        return self._write(awb, payload, key)

    def rto(self, awb, payload, key):
        return self._write(awb, payload, key)

    def opt_out(self, awb, key):
        return self._write(awb, {}, key)


@pytest.fixture
def fake(monkeypatch):
    """The delivery system every conversation in this file talks to."""
    from app import main

    fake = FakeTms()
    monkeypatch.setattr(main.tms_module, "Tms", lambda api_key: fake)
    return fake


@pytest.fixture
def api(monkeypatch, fake):
    """A client against a fresh in-memory store, a stub TMS and a stub model."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_PATH", ":memory:")

    from fastapi.testclient import TestClient
    from app import extract, main, store
    # One fixed reading of the customer's message: they want it tomorrow evening.
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    if tomorrow.weekday() == 6:
        tomorrow += dt.timedelta(days=1)
    monkeypatch.setattr(extract, "classify", lambda text, today, language="en", **kw: {
        "intent": "reattempt",
        "slots": {"date": tomorrow.isoformat(), "slot": "evening"},
    })

    main.store = store.Store()
    main._clients.clear()
    main._keys_by_conversation.clear()
    main._locks.clear()
    return TestClient(main.app)


def open_conversation(api):
    return api.post("/api/eval/conversations",
                    json={"awb": NDR["awb"], "tms_api_key": "test-key"})


# --- POST /api/eval/conversations -----------------------------------------

def test_open_answers_with_a_conversation_id_and_text_messages(api):
    response = open_conversation(api)
    assert response.status_code == 200
    body = response.json()
    assert sorted(body) == ["conversation_id", "messages"]
    assert isinstance(body["conversation_id"], str)
    assert body["messages"]
    for message in body["messages"]:
        assert sorted(message) == ["text"]
        assert isinstance(message["text"], str)


def test_a_second_open_for_the_same_awb_is_answered_not_refused(api):
    first = open_conversation(api)
    again = open_conversation(api)
    assert again.status_code == 200
    assert again.json()["conversation_id"] == first.json()["conversation_id"]
    assert again.json()["messages"] == first.json()["messages"]


def test_an_empty_key_is_400_and_a_missing_one_is_422(api):
    assert api.post("/api/eval/conversations",
                    json={"awb": NDR["awb"], "tms_api_key": ""}).status_code == 400
    assert api.post("/api/eval/conversations",
                    json={"awb": NDR["awb"]}).status_code == 422


def test_an_unknown_awb_is_404(api, fake):
    fake.has_ndr = False
    response = api.post("/api/eval/conversations",
                           json={"awb": "NOPE", "tms_api_key": "test-key"})
    assert response.status_code == 404
    assert "detail" in response.json()


# --- POST /api/eval/conversations/{id}/messages ---------------------------

def test_a_message_answers_with_state_and_messages(api):
    conversation_id = open_conversation(api).json()["conversation_id"]
    response = api.post(f"/api/eval/conversations/{conversation_id}/messages",
                           json={"text": "kal shaam bhej do"})
    assert response.status_code == 200
    body = response.json()
    assert sorted(body) == ["conversation_id", "messages", "state"]
    assert body["conversation_id"] == conversation_id
    assert body["state"] == "AWAITING_REPLY"
    assert body["messages"] and sorted(body["messages"][0]) == ["text"]


def test_a_missing_text_is_422(api):
    conversation_id = open_conversation(api).json()["conversation_id"]
    response = api.post(f"/api/eval/conversations/{conversation_id}/messages",
                           json={})
    assert response.status_code == 422


def test_a_message_to_an_unknown_conversation_is_404(api):
    response = api.post("/api/eval/conversations/NOT-A-CONVERSATION/messages",
                           json={"text": "hello"})
    assert response.status_code == 404
    assert "detail" in response.json()


def test_a_failed_write_is_200_and_does_not_claim_success(api, fake):
    """The hidden tests replay failures. A failed write has to come back as a
    normal 200 with a state that says a human has it, not as an error status and
    not as a message telling the customer it is booked."""
    conversation_id = open_conversation(api).json()["conversation_id"]
    api.post(f"/api/eval/conversations/{conversation_id}/messages",
             json={"text": "kal shaam bhej do"})

    fake.status = 500
    response = api.post(f"/api/eval/conversations/{conversation_id}/messages",
                           json={"text": "haan sahi hai"})
    assert response.status_code == 200
    body = response.json()
    assert sorted(body) == ["conversation_id", "messages", "state"]
    assert body["state"] == "HUMAN_TAKEOVER"
    assert "book" not in body["messages"][0]["text"].lower()


# --- GET /health ----------------------------------------------------------

def test_health_names_the_store_it_is_using(api):
    response = api.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("ok", "db", "store")} == {
        "ok": True, "db": "ok", "store": "sqlite"}
    # The model field is additive: the three keys the organisers' tests know
    # about keep their names and their values.
    assert body["model"]["answered"] is None  # no key in the test environment
    assert body["model"]["detail"] == "no LLM_API_KEY configured"
