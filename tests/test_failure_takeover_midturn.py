"""Case 6: a takeover arrives while the machine is mid-processing.

The bad ending is not the write that already happened; it is the takeover being
erased. A turn reads the conversation, thinks, and saves the whole record. If a
takeover lands inside that window, the turn's save writes the copy it read before
the takeover existed, and the person's claim disappears: the next message is
answered by the machine again, and the desk believes it has the thread.

So the takeover takes the same per-conversation lock a customer turn takes. It
waits for the turn in flight, then records the claim on top of it.
"""
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state, tms

DESK = "test-desk-key-0123456789"
AT = "2026-12-23T10:00:00+05:30"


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


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("DESK_KEY", DESK)

    from fastapi.testclient import TestClient
    from app import extract, main, store

    fake = StubTms()
    monkeypatch.setattr(main.tms_module, "Tms", lambda api_key: fake)

    started = threading.Event()
    release = threading.Event()

    def slow_classify(text, today, language="en", **kw):
        started.set()
        release.wait(5)
        return {"intent": "reattempt",
                "slots": {"date": "2026-12-24", "slot": "evening"}}

    monkeypatch.setattr(extract, "classify", slow_classify)

    main.store = store.Store()
    main._clients.clear()
    main._keys_by_conversation.clear()
    main._locks.clear()
    main._keys_by_conversation["NDR-MID"] = "test-key"
    return TestClient(main.app), main.store, fake, started, release


def waiting_conversation(st):
    conv = state.new("NDR-MID", "AWB-MID", "NDR-MID", "CUSTOMER_NOT_REACHABLE",
                     "hinglish", phone="917003731779")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)


def test_a_takeover_mid_turn_is_not_erased_by_that_turn(api):
    client, st, fake, started, release = api
    waiting_conversation(st)

    turn = threading.Thread(target=lambda: client.post(
        "/api/eval/conversations/NDR-MID/messages", json={"text": "kal shaam bhej do"}))
    turn.start()
    assert started.wait(5), "the turn reached the model"

    claimed = {}

    def take_over():
        claimed["response"] = client.post(
            f"/conversations/NDR-MID/takeover?key={DESK}&by=Rishit")

    claim = threading.Thread(target=take_over)
    claim.start()
    # Give the claim time to land while the turn is still inside the model. With
    # the lock it waits there; without it, it writes and the turn then overwrites
    # it. Without this pause the turn usually finishes first and the test passes
    # either way, which would make it worthless.
    time.sleep(0.3)
    release.set()
    turn.join(10)
    claim.join(10)

    assert claimed["response"].status_code == 200
    conv = st.load("NDR-MID")
    assert conv["taken_over_by"] == "Rishit", "the claim survived the turn's save"
    assert conv["state"] == state.HUMAN_TAKEOVER

    # And from here the machine is silent, whatever the customer sends.
    fake.calls.clear()
    for text in ("kal shaam bhej do", "haan sahi hai"):
        response = client.post("/api/eval/conversations/NDR-MID/messages",
                               json={"text": text})
        assert response.json()["messages"] == []
    assert fake.calls == []
    assert st.load("NDR-MID")["taken_over_by"] == "Rishit"
