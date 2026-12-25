"""A message turn after a restart still has a TMS key.

The brief's body for a message turn is {"text"} only, so the key arrives once,
on the call that starts the conversation. It used to live in a dict in memory:
a Render spin-down between two of a grader's calls turned every following turn
into 400 "tms_api_key is required", and no agent logic could fix it because the
grader has no way to send the key again.

So the key is kept per conversation, in the store, and read back when memory is
empty. This is the restart, written as a test: start, forget everything held in
memory, send a message.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import main, state, tms

AT = "2026-12-25T10:00:00+05:30"
NDR = {
    "ndr_id": "NDR-KEY", "awb": "DLV-KEY", "brand": "Wakefit",
    "reason_code": "CUSTOMER_NOT_REACHABLE", "cod_amount": 499,
    "payment_mode": "COD",
    "customer": {"name": "customer", "phone": "917003731779",
                 "preferred_language": None},
    "address": {"line1": "x", "city": "Mumbai", "pincode": "400001"},
}


class FakeClient:
    """Enough of the delivery system to start a conversation."""

    def __init__(self):
        self.calls = []

    def request(self, method, path, **kwargs):
        return tms.Result(200, {"data": [NDR]}, 1, True)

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
def wired(client, monkeypatch):
    api, store = client
    seen = []
    fake = FakeClient()

    monkeypatch.setattr(main, "find_ndr", lambda awb, c: dict(NDR, awb=awb))

    def client_for(api_key):
        seen.append(api_key)
        if not api_key:
            from fastapi import HTTPException
            raise HTTPException(400, "tms_api_key is required")
        return fake

    monkeypatch.setattr(main, "client_for", client_for)
    monkeypatch.setattr(main, "today", lambda: __import__("datetime").date(2026, 12, 25))
    monkeypatch.setattr(main, "now", lambda: AT)
    return api, store, seen, fake


def test_a_turn_after_a_restart_still_has_the_key(wired):
    api, store, seen, fake = wired
    opened = api.post("/api/eval/conversations",
                      json={"awb": "DLV-KEY", "tms_api_key": "tenant-key-abc"})
    assert opened.status_code == 200
    conversation_id = opened.json()["conversation_id"]
    assert store.key_for(conversation_id) == "tenant-key-abc", "the key is on disk"

    # The restart: nothing in memory any more, exactly what a spin-down leaves.
    main._keys_by_conversation.clear()
    assert main.key_for_conversation(conversation_id) == "tenant-key-abc"

    replied = api.post(f"/api/eval/conversations/{conversation_id}/messages",
                       json={"text": "kal shaam bhej do"})
    assert replied.status_code == 200, replied.json()
    assert replied.json()["messages"], "the customer gets an answer, not a 400"
    assert seen[-1] == "tenant-key-abc", "the stored key is the one used"


def test_a_conversation_with_no_key_anywhere_still_says_400(wired):
    api, store, seen, fake = wired
    conv = state.new("NDR-NOKEY", "DLV-NOKEY", "NDR-NOKEY", "CUSTOMER_NOT_REACHABLE",
                     "en", phone="917003731779")
    store.save(conv, AT)

    response = api.post("/api/eval/conversations/NDR-NOKEY/messages",
                        json={"text": "hello"})
    assert response.status_code == 400
    assert "tms_api_key" in response.json()["detail"]


def test_the_key_is_never_rendered_on_a_page(wired):
    """It is a sandbox tenant key, and it still must not appear anywhere a
    visitor can read."""
    api, store, seen, fake = wired
    opened = api.post("/api/eval/conversations",
                      json={"awb": "DLV-KEY", "tms_api_key": "tenant-key-abc"})
    conversation_id = opened.json()["conversation_id"]

    for path in (f"/conversations/{conversation_id}", "/conversations", "/writes",
                 "/export.csv"):
        body = api.get(path).text
        assert "tenant-key-abc" not in body, f"{path} leaks the key"
