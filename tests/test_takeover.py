"""The desk takes a conversation over.

The brief asks the desk to see everything and take any conversation over. The
pages gave the desk the seeing half; this is the other half, and it is the one
place in the app where a page changes a conversation. What has to hold:

- without the desk key the route refuses and nothing changes;
- with it the conversation is in HUMAN_TAKEOVER, with who took it and when;
- the machine then answers nothing for that conversation and writes nothing,
  whatever the customer sends;
- the route itself never reaches the delivery system.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state, tms

DESK = "test-desk-key-0123456789"
AT = "2026-12-23T10:00:00+05:30"


class StubTms:
    """Every call recorded, every write accepted. Nothing here is the network."""

    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, awb, payload, key):
        self.calls.append(name)
        return tms.Result(200, {"ok": True}, 1, True)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt", awb, payload, key)

    def address(self, awb, payload, key):
        return self._write("address", awb, payload, key)

    def payment_mode(self, awb, payload, key):
        return self._write("payment_mode", awb, payload, key)

    def rto(self, awb, payload, key):
        return self._write("rto", awb, payload, key)

    def opt_out(self, awb, key):
        return self._write("opt_out", awb, {}, key)


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setenv("DESK_KEY", DESK)


@pytest.fixture
def stub(monkeypatch):
    from app import extract, main

    fake = StubTms()
    monkeypatch.setattr(main.tms_module, "Tms", lambda api_key: fake)
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    if tomorrow.weekday() == 6:
        tomorrow += dt.timedelta(days=1)
    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": tomorrow.isoformat(),
                                      "slot": "evening"},
                        })
    return fake


@pytest.fixture
def api(client, stub):
    """A client, a fresh store, a stub delivery system and a stub model."""
    from app import main
    api, store = client
    main._clients.clear()
    main._keys_by_conversation.clear()
    main._locks.clear()
    main._keys_by_conversation["NDR-HELD"] = "test-key"
    return api, store


def waiting(st, conversation_id="NDR-HELD", at=AT):
    """A conversation the machine is still handling, waiting on the customer."""
    conv = state.new(conversation_id, "AWB-" + conversation_id, conversation_id,
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone="9167021521",
                     brand="Wakefit")
    conv["state"] = state.AWAITING_REPLY
    conv["timeline"] = [{"at": at, "event": "opened", "from": "OPENING_SENT",
                         "to": state.AWAITING_REPLY}]
    conv["turns"] = [{"at": at, "customer": None, "replies": ["Namaste."],
                      "intent": None, "slots": {}, "guard": None, "note": "",
                      "from": "OPENING_SENT", "to": state.AWAITING_REPLY}]
    st.save(conv, at)
    return conv


# --- the key --------------------------------------------------------------

def test_without_the_desk_key_the_route_refuses_and_nothing_changes(api, desk):
    client, st = api
    waiting(st)
    response = client.post("/conversations/NDR-HELD/takeover")
    assert response.status_code == 403

    conv = st.load("NDR-HELD")
    assert conv["state"] == state.AWAITING_REPLY
    assert not conv.get("taken_over_by")
    assert len(conv["timeline"]) == 1


def test_a_wrong_key_is_refused_too(api, desk):
    client, st = api
    waiting(st)
    assert client.post("/conversations/NDR-HELD/takeover?key=nope").status_code == 403
    assert st.load("NDR-HELD")["state"] == state.AWAITING_REPLY


def test_with_the_desk_key_the_conversation_is_taken_over(api, desk):
    client, st = api
    waiting(st)
    response = client.post(f"/conversations/NDR-HELD/takeover?key={DESK}")
    assert response.status_code == 200

    conv = st.load("NDR-HELD")
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert conv["taken_over_by"] == "the desk"
    assert conv["taken_over_at"]
    assert conv["timeline"][-1]["event"] == "handoff"
    assert conv["turns"][-1]["note"] == "taken over by the desk"
    assert "taken over by the desk" in conv["timeline"][-1]["why"]


def test_who_took_it_is_recorded_when_it_is_named(api, desk):
    client, st = api
    waiting(st)
    client.post(f"/conversations/NDR-HELD/takeover?key={DESK}&by=Rishit")
    conv = st.load("NDR-HELD")
    assert conv["taken_over_by"] == "Rishit"
    assert conv["turns"][-1]["note"] == "taken over by Rishit"


def test_the_route_never_writes_to_the_delivery_system(api, desk, stub):
    client, st = api
    waiting(st)
    client.post(f"/conversations/NDR-HELD/takeover?key={DESK}")
    assert stub.calls == []
    assert st.recent_writes() == []


def test_an_unknown_conversation_is_404(api, desk):
    client, st = api
    response = client.post(f"/conversations/NOT-A-CONVERSATION/takeover?key={DESK}")
    assert response.status_code == 404
    assert "NOT-A-CONVERSATION" in response.text


def test_a_finished_conversation_is_refused_rather_than_reopened(api, desk):
    """Its outcome is what the pilot is scored on, so a takeover does not get to
    rewrite it."""
    client, st = api
    conv = waiting(st, conversation_id="NDR-DONE")
    conv["state"] = state.NO_REPLY
    conv["outcome"] = state.NO_REPLY
    st.save(conv, AT)

    response = client.post(f"/conversations/NDR-DONE/takeover?key={DESK}")
    assert response.status_code == 409
    assert st.load("NDR-DONE")["state"] == state.NO_REPLY


def test_taking_over_twice_is_not_an_error(api, desk):
    client, st = api
    waiting(st)
    client.post(f"/conversations/NDR-HELD/takeover?key={DESK}")
    first = st.load("NDR-HELD")["taken_over_at"]
    assert client.post(f"/conversations/NDR-HELD/takeover?key={DESK}").status_code == 200
    conv = st.load("NDR-HELD")
    assert conv["taken_over_at"] == first
    assert sum(1 for t in conv["turns"] if "taken over" in (t.get("note") or "")) == 1


# --- the machine stops ----------------------------------------------------

def test_a_customer_message_while_held_gets_no_reply_and_no_write(api, desk, stub):
    client, st = api
    waiting(st)
    client.post(f"/conversations/NDR-HELD/takeover?key={DESK}")

    # The same two messages book a re-attempt when the machine is handling the
    # conversation, so this is the control the test needs.
    for text in ("kal shaam bhej do", "haan sahi hai"):
        response = client.post("/api/eval/conversations/NDR-HELD/messages",
                               json={"text": text})
        assert response.status_code == 200
        assert response.json()["messages"] == []
        assert response.json()["state"] == state.HUMAN_TAKEOVER

    assert stub.calls == []
    assert st.recent_writes() == []

    conv = st.load("NDR-HELD")
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert conv["outcome"] is None
    assert conv["turns"][-1]["customer"] == "haan sahi hai"
    assert conv["turns"][-1]["replies"] == []
    assert "machine stayed quiet" in conv["turns"][-1]["note"]


def test_without_the_takeover_those_messages_would_book(api, stub):
    """The control: the same conversation, not taken over, writes."""
    client, st = api
    waiting(st)
    client.post("/api/eval/conversations/NDR-HELD/messages",
                json={"text": "kal shaam bhej do"})
    response = client.post("/api/eval/conversations/NDR-HELD/messages",
                           json={"text": "haan sahi hai"})
    assert response.json()["state"] == state.REATTEMPT
    assert stub.calls == ["reattempt"]
    assert len(st.recent_writes()) == 1


# --- what the desk sees ---------------------------------------------------

def test_the_queue_offers_the_action_in_the_desk_view(api, desk):
    client, st = api
    waiting(st, conversation_id="NDR-QUEUED")
    conv = st.load("NDR-QUEUED")
    conv["state"] = state.HUMAN_TAKEOVER
    st.save(conv, AT)

    masked = client.get("/queue").text
    assert "<form" not in masked
    assert "needs the desk key" in masked

    desk_view = client.get(f"/queue?key={DESK}").text
    assert f'action="/conversations/NDR-QUEUED/takeover"' in desk_view
    assert "Take over" in desk_view


def test_the_conversation_list_marks_who_holds_it(api, desk):
    client, st = api
    waiting(st)
    client.post(f"/conversations/NDR-HELD/takeover?key={DESK}&by=Rishit")
    body = client.get("/conversations").text
    assert "held by Rishit" in body


def test_the_audit_page_shows_the_takeover(api, desk):
    client, st = api
    waiting(st)
    client.post(f"/conversations/NDR-HELD/takeover?key={DESK}&by=Rishit")
    body = client.get("/conversations/NDR-HELD").text
    assert "held by" in body
    assert "Rishit" in body
    assert "taken over by Rishit" in body
    assert "handoff" in body


def test_a_machine_handoff_can_be_claimed_by_a_person(api, desk):
    """The queue is mostly conversations the machine handed over with nobody's
    name on them. Taking one of those has to record the person, or the button
    does nothing on exactly the rows the desk opens the page for."""
    client, st = api
    conv = waiting(st, conversation_id="NDR-MACHINE")
    conv["state"] = state.HUMAN_TAKEOVER
    conv["timeline"] = conv["timeline"] + [{
        "at": AT, "event": "handoff", "from": "CLASSIFY",
        "to": state.HUMAN_TAKEOVER, "why": "still unclassified"}]
    st.save(conv, AT)

    assert client.post("/conversations/NDR-MACHINE/takeover?key=%s&by=Rishit"
                       % DESK).status_code == 200
    claimed = st.load("NDR-MACHINE")
    assert claimed["state"] == state.HUMAN_TAKEOVER
    assert claimed["taken_over_by"] == "Rishit"
    assert claimed["turns"][-1]["note"] == "taken over by Rishit"
    assert claimed["timeline"][-1]["event"] == "takeover"
    assert claimed["timeline"][-1]["by"] == "Rishit"

    # And once claimed, a second click changes nothing and adds no second note.
    client.post("/conversations/NDR-MACHINE/takeover?key=%s&by=Someone" % DESK)
    again = st.load("NDR-MACHINE")
    assert again["taken_over_by"] == "Rishit"
    assert sum(1 for t in again["turns"] if "taken over" in (t.get("note") or "")) == 1
