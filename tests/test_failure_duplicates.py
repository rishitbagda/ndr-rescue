"""Case 1: the same event or message delivered twice, including at once.

A courier webhook that fires twice is normal, and two in flight at the same
moment is what a retrying sender does. Neither may create a second conversation
and neither may write twice: a duplicate write is a second delivery attempt the
brand pays for.

The protections are a conversation id derived from the NDR, a per-conversation
lock, and an idempotency key derived from the request. These tests fail if any of
the three is removed.
"""
import datetime as dt
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import tms

NDR = {
    "ndr_id": "NDR-DUP-1",
    "awb": "AWB-DUP-1",
    "brand": "Wakefit",
    "reason_code": "CUSTOMER_NOT_REACHABLE",
    "cod_amount": 399,
    "payment_mode": "COD",
    "customer": {"name": "Kavya", "phone": "9167021521", "preferred_language": None},
    "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
}


class CountingTms:
    """The delivery system. Counts every call, so a double write is visible."""

    def __init__(self):
        self.calls = []
        self.lookups = 0
        self.lock = threading.Lock()

    def request(self, method, path):
        return tms.Result(200, {"data": [NDR]}, 1, True)

    def shipment(self, awb):
        with self.lock:
            self.lookups += 1
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, *args):
        with self.lock:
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
def api(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_PATH", ":memory:")

    from fastapi.testclient import TestClient
    from app import extract, main, store

    fake = CountingTms()
    monkeypatch.setattr(main.tms_module, "Tms", lambda api_key: fake)
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    if tomorrow.weekday() == 6:
        tomorrow += dt.timedelta(days=1)
    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": tomorrow.isoformat(),
                                      "slot": "evening"}})

    main.store = store.Store()
    main._clients.clear()
    main._keys_by_conversation.clear()
    main._locks.clear()
    return TestClient(main.app), main.store, fake


def open_once(api):
    return api.post("/api/eval/conversations",
                    json={"awb": NDR["awb"], "tms_api_key": "test-key"})


def test_the_same_ndr_event_twice_is_one_conversation(api):
    client, st, fake = api
    first = open_once(client).json()
    second = open_once(client).json()

    assert first["conversation_id"] == second["conversation_id"]
    assert len(st.recent(50)) == 1
    assert second["messages"] == first["messages"]
    # The second event must be answered from where the first got to, not by
    # starting the conversation again: a restart asks the delivery system for
    # the shipment a second time and sends the customer a second opening.
    assert fake.lookups == 1, "the second event re-ran the opening"


def test_the_same_message_twice_writes_once(api):
    client, st, fake = api
    conversation_id = open_once(client).json()["conversation_id"]

    client.post(f"/api/eval/conversations/{conversation_id}/messages",
                json={"text": "kal shaam bhej do"})
    client.post(f"/api/eval/conversations/{conversation_id}/messages",
                json={"text": "haan sahi hai"})
    assert fake.calls == ["reattempt"]

    # The same confirmation again, after the conversation has finished.
    again = client.post(f"/api/eval/conversations/{conversation_id}/messages",
                        json={"text": "haan sahi hai"})
    assert again.status_code == 200
    assert again.json()["messages"] == []
    assert fake.calls == ["reattempt"]
    assert len(st.recent_writes(50)) == 1


def test_two_identical_messages_in_flight_write_once(api):
    """Two requests at the same moment, which is what a retrying sender does."""
    client, st, fake = api
    conversation_id = open_once(client).json()["conversation_id"]
    client.post(f"/api/eval/conversations/{conversation_id}/messages",
                json={"text": "kal shaam bhej do"})

    results = []
    barrier = threading.Barrier(2)

    def send():
        barrier.wait()
        response = client.post(f"/api/eval/conversations/{conversation_id}/messages",
                               json={"text": "haan sahi hai"})
        results.append(response.status_code)

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [200, 200]
    assert fake.calls == ["reattempt"], "one write, not two"
    assert len(st.recent_writes(50)) == 1
    assert st.load(conversation_id)["state"] == "reattempt"
