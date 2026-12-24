"""Case 10: the model provider is down.

The model is a dependency, not a part of the machine: if it is unreachable the
conversation still has to move, and it has to move in the safe direction. A dead
provider is `unknown`, `unknown` asks one question and then hands over, nothing
is written, and the endpoint answers the customer instead of returning a 500.
"""
import datetime as dt
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, state, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)


class DeadProvider:
    """Every call fails the way a refused connection does."""

    def __init__(self):
        self.calls = 0

    def post(self, *args, **kwargs):
        self.calls += 1
        raise httpx.ConnectError("name resolution failed")

    def close(self):
        pass


class CountingTms:
    def __init__(self):
        self.calls = []

    def request(self, method, path):
        return tms.Result(200, {"data": [{
            "ndr_id": "NDR-DOWN-2", "awb": "AWB-DOWN-2", "brand": "Wakefit",
            "reason_code": "CUSTOMER_NOT_REACHABLE", "cod_amount": 399,
            "payment_mode": "COD",
            "customer": {"name": "Kavya", "phone": "9167021521"},
            "address": {"line1": "108, Civil Lines", "city": "Mumbai",
                        "pincode": "400013"}}]}, 1, True)

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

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


def test_a_refused_connection_is_unknown_not_an_exception(monkeypatch):
    from app import extract
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: None)
    provider = DeadProvider()
    result = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                              client=provider)
    assert result["intent"] == "unknown"
    assert result["slots"] == {}
    # The turn has to be able to say why it is unknown, and a refused connection
    # is not a customer nobody could understand.
    assert result["model_error"]["detail"] == "ConnectError"
    assert result["model_error"]["tried"] == ["gpt-4o-mini"]
    # A refused connection is not a rate limit: it is retried, because a blip
    # can clear, and then given up on. Three calls and two short waits, and the
    # waits are patched out here so the suite does not sleep for two seconds.
    assert provider.calls == 3


def test_a_dead_provider_asks_once_then_hands_over(monkeypatch):
    from app import store as store_module

    provider = DeadProvider()
    original = extract.classify
    monkeypatch.setattr(
        extract, "classify",
        lambda text, today, language="en", **kw: original(text, today, language,
                                                         client=provider))

    st = store_module.Store(":memory:")
    fake = CountingTms()
    conv = state.new("NDR-DOWN", "AWB-DOWN", "NDR-DOWN", "CUSTOMER_NOT_REACHABLE",
                     "hinglish", phone="917003731779", payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)

    conv, first = flow.handle(conv, "kal shaam bhej do", AT, st, fake, TODAY)
    conv, second = flow.handle(conv, "haan bhej do", AT, st, fake, TODAY)

    assert first and second, "the customer is answered even with no model"
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert fake.calls == [], "a dead provider must never produce a write"
    assert conv["outcome"] is None


def test_the_endpoint_answers_when_the_provider_raises(monkeypatch):
    """The failure a raise would cause at the edge: a 500 with the customer
    unanswered. The flow catches it and answers."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_PATH", ":memory:")

    from fastapi.testclient import TestClient
    from app import main, store

    fake = CountingTms()
    monkeypatch.setattr(main.tms_module, "Tms", lambda api_key: fake)

    main.store = store.Store()
    main._clients.clear()
    main._keys_by_conversation.clear()
    main._locks.clear()

    def dead(*args, **kwargs):
        raise RuntimeError("the provider is down")

    monkeypatch.setattr(extract, "classify", dead)

    api = TestClient(main.app)
    opened = api.post("/api/eval/conversations",
                      json={"awb": "AWB-DOWN-2", "tms_api_key": "test-key"})
    assert opened.status_code == 200
    conversation_id = opened.json()["conversation_id"]

    replied = api.post(f"/api/eval/conversations/{conversation_id}/messages",
                       json={"text": "kal shaam bhej do"})
    assert replied.status_code == 200
    assert replied.json()["messages"], "the customer still gets an answer"
    assert fake.calls == []
