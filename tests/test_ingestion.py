"""An NDR can arrive without the grader.

The deployed service had no ingestion path. poll_once() was defined and never
called, and POST /webhook answered {"received": true} and did nothing, while
ARCHITECTURE described a poller. So the only way a conversation ever started was
the evaluator's own endpoint.

Two routes now start conversations from the delivery system: the webhook the
kick-off call describes, and a poll for a scheduler outside the instance. Both
use the same key discipline as /cron/sweep, and both use the instance's own
tenant key, because the delivery system does not know ours.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import main, state, tms

AT = "2026-12-25T10:00:00+05:30"
DESK = "desk-key-for-the-test"
TENANT = "tenant-key-from-the-environment"


def ndr(awb):
    return {
        "ndr_id": f"NDR-{awb}", "awb": awb, "brand": "Plum",
        "reason_code": "CUSTOMER_NOT_REACHABLE", "cod_amount": 499,
        "payment_mode": "COD",
        "customer": {"name": "customer", "phone": "917003731779",
                     "preferred_language": None},
        "address": {"line1": "x", "city": "Pune", "pincode": "411001"},
    }


class FakeClient:
    def __init__(self, open_rows):
        self.open_rows = open_rows
        self.calls = []

    def all_ndr(self, status="open"):
        return [ndr(awb) for awb in self.open_rows]

    def request(self, method, path, **kwargs):
        return tms.Result(200, {"data": []}, 1, True)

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
    fake = FakeClient(["DLV-1", "DLV-2"])
    monkeypatch.setattr(main, "client_for", lambda api_key: fake)
    monkeypatch.setattr(main, "find_ndr",
                        lambda awb, c: ndr(awb) if awb in ("DLV-1", "DLV-2") else None)
    monkeypatch.setattr(main, "now", lambda: AT)
    monkeypatch.setattr(main, "today", lambda: dt.date(2026, 12, 25))
    monkeypatch.setenv("DESK_KEY", DESK)
    monkeypatch.setenv("TMS_API_KEY", TENANT)
    return api, store, fake


def test_the_webhook_starts_the_conversation(wired):
    api, store, fake = wired
    response = api.post("/webhook", params={"key": DESK}, json={"awb": "DLV-1"})

    assert response.status_code == 200
    body = response.json()
    assert body["received"] is True and body["started"] is True
    assert store.load("NDR-DLV-1") is not None, "the conversation exists"
    assert body["messages"], "and the customer was written to"


def test_a_webhook_that_fires_twice_starts_one_conversation(wired):
    api, store, fake = wired
    api.post("/webhook", params={"key": DESK}, json={"awb": "DLV-1"})
    again = api.post("/webhook", params={"key": DESK},
                     json={"event": "ndr.created", "data": {"awb": "DLV-1"}})

    assert again.status_code == 200
    assert again.json()["started"] is False
    assert again.json()["conversation_id"] == "NDR-DLV-1"


def test_the_webhook_needs_the_desk_key(wired):
    api, store, fake = wired
    assert api.post("/webhook", json={"awb": "DLV-1"}).status_code == 404
    assert api.post("/webhook", params={"key": "wrong"},
                    json={"awb": "DLV-1"}).status_code == 404
    assert store.load("NDR-DLV-1") is None


def test_without_a_tenant_key_the_routes_say_so(wired, monkeypatch):
    api, store, fake = wired
    monkeypatch.delenv("TMS_API_KEY", raising=False)

    response = api.post("/cron/poll", params={"key": DESK})
    assert response.status_code == 503
    assert "TMS_API_KEY" in response.json()["detail"]


def test_an_unknown_awb_is_a_404(wired):
    api, store, fake = wired
    assert api.post("/webhook", params={"key": DESK},
                    json={"awb": "DLV-NOPE"}).status_code == 404


def test_the_poll_starts_one_conversation_per_open_ndr(wired):
    api, store, fake = wired
    first = api.post("/cron/poll", params={"key": DESK}).json()
    assert first["started"] == 2
    assert store.load("NDR-DLV-1") and store.load("NDR-DLV-2")

    second = api.post("/cron/poll", params={"key": DESK}).json()
    assert second["started"] == 0, "a poll that runs every five minutes is idempotent"
    assert second["failed"] == []


def test_one_poll_starts_at_most_five_and_the_next_continues(wired, monkeypatch):
    """The sandbox holds two thousand open NDRs. A poll with no ceiling would
    start every one of them on its first run."""
    api, store, fake = wired
    monkeypatch.setattr(fake, "all_ndr",
                        lambda status="open": [ndr(f"DLV-{n:03d}") for n in range(12)])

    first = api.post("/cron/poll", params={"key": DESK}).json()
    assert first["started"] == 5, "five a run, not two thousand"
    assert first["limit"] == 5 and first["capped"] is True

    second = api.post("/cron/poll", params={"key": DESK}).json()
    assert second["started"] == 5, "the next run carries on where the last stopped"
    assert second["skipped"] == 5, "and does not restart the five it already has"

    third = api.post("/cron/poll", params={"key": DESK}).json()
    assert third["started"] == 2
    assert third["capped"] is False


def test_the_cap_is_configuration(wired, monkeypatch):
    api, store, fake = wired
    monkeypatch.setenv("POLL_LIMIT", "1")
    monkeypatch.setattr(fake, "all_ndr",
                        lambda status="open": [ndr(f"DLV-{n:03d}") for n in range(3)])
    body = api.post("/cron/poll", params={"key": DESK}).json()
    assert body["started"] == 1 and body["limit"] == 1


def test_the_poll_needs_the_desk_key(wired):
    api, store, fake = wired
    assert api.post("/cron/poll").status_code == 404
    assert store.load("NDR-DLV-1") is None


def test_one_bad_row_does_not_stop_the_poll(wired, monkeypatch):
    api, store, fake = wired
    original = fake.all_ndr

    def all_ndr(status="open"):
        return [{"awb": ""}, ndr("DLV-2")]

    monkeypatch.setattr(fake, "all_ndr", all_ndr)
    body = api.post("/cron/poll", params={"key": DESK}).json()
    assert body["started"] == 1
    assert store.load("NDR-DLV-2") is not None
    monkeypatch.setattr(fake, "all_ndr", original)
