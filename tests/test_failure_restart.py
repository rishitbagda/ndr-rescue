"""Case 3: the process restarts between the write and the reply.

The host redeploys, or the free instance sleeps. Whatever was in memory is gone;
what has to survive is the conversation and the idempotency key, because the key
is the only thing that makes a second attempt safe.

Run against a file store, and against Postgres when DATABASE_URL is set, because
Postgres is what the host uses and a test that only passes on SQLite proves
nothing about the deploy.
"""
import datetime as dt
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, store as store_module, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)

# A fresh identity per test: a Postgres database keeps its rows between runs and
# between tests, so a fixed AWB would find an earlier finished write and skip the
# one this test is about.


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


def a_conversation(conversation, awb):
    conv = state.new(conversation, awb, conversation,
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone="917003731779",
                     payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    return conv


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """A store, a restart, and the second store. Postgres when it is configured."""
    from app import extract

    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": "2026-12-24", "slot": "evening"}})

    def build():
        url = os.environ.get("DATABASE_URL")
        if url:
            from app.pg import PgStore
            return PgStore(url)
        return store_module.Store(str(tmp_path / "restart.db"))

    run = uuid.uuid4().hex[:10]
    conversation = f"NDR-RESTART-{run}"
    awb = f"AWB-RESTART-{run}"

    first = build()
    first.save(a_conversation(conversation, awb), AT)
    fake = StubTms()
    conv, _ = flow.handle(first.load(conversation), "kal shaam bhej do", AT,
                          first, fake, TODAY)
    conv, messages = flow.handle(conv, "haan sahi hai", AT, first, fake, TODAY)
    assert fake.calls == ["reattempt"]
    first.close()

    second = build()          # the restart: nothing carried over but the store
    return first, second, fake, conv, conversation, awb


def test_the_conversation_and_its_key_survive_a_restart(stores):
    first, second, fake, before, conversation, awb = stores
    reloaded = second.load(conversation)

    assert reloaded is not None, "the conversation is in the store, not in memory"
    assert reloaded["state"] == state.REATTEMPT
    assert reloaded["outcome"] == state.REATTEMPT
    keys = [entry["key"] for entry in reloaded["timeline"]
            if entry.get("event") == "write_attempted"]
    assert keys, "the idempotency key is on the timeline"
    mine = [row for row in second.recent_writes(500) if row["awb"] == awb]
    assert keys[-1] == mine[0]["key"]
    second.close()


def test_a_message_after_the_restart_does_not_write_again(stores):
    first, second, fake, before, conversation, awb = stores
    reloaded = second.load(conversation)
    conv, messages = flow.handle(reloaded, "haan sahi hai", AT, second, fake, TODAY)

    assert fake.calls == ["reattempt"], "no second write after the restart"
    assert messages == []
    assert conv["state"] == state.REATTEMPT
    assert len([r for r in second.recent_writes(500) if r["awb"] == awb]) == 1
    second.close()


def test_the_same_key_comes_back_for_the_same_request(stores):
    """The point of the key: a person or a process retrying the same write gets
    the key that already went out, not a new one."""
    first, second, fake, before, conversation, awb = stores
    row = [r for r in second.recent_writes(500) if r["awb"] == awb][0]
    # The payload the flow built, from the conversation as it came back: the key
    # is derived from it, so this is the only honest way to ask for the same key.
    payload = flow.build_payload(second.load(conversation))
    key, already = second.reserve(awb, "reattempt", payload, AT)
    assert key == row["key"]
    assert already, "a finished write is not attempted again"
    second.close()
