"""The customer channel: a chat page a judge can open and reply in.

The brief's architecture puts a customer channel between the agent and the
delivery system, and the two evaluator endpoints answer it in JSON. This page is
the human version, on the six synthetic demo conversations. Every test here is
about the walls around it: it cannot create a conversation, cannot reach the
delivery system, cannot write to the ledger, and a refresh cannot send twice.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras, play, state

AT = "2026-12-26T16:00:00+05:30"
YES = "Haan sahi hai"


def load(api):
    api.post("/conversations/demo", follow_redirects=False)


def test_the_page_shows_the_conversation_and_a_reply_box(client):
    api, st = client
    load(api)
    body = api.get("/play/DEMO-0002").text

    assert "Play the customer" in body
    assert "kal aa jao, 3 baje ke baad" in body, "the customer's own turn is there"
    assert "Confirm kar raha hoon" in body, "and the agent's reply"
    assert 'name="text"' in body and "Send as the customer" in body
    assert "synthetic" in body
    assert "9100000002" not in body, "a phone number is masked here like anywhere"


def test_only_the_demo_ids_are_playable(client):
    api, st = client
    real = state.new("NDR-REAL", "AWB-REAL", "NDR-REAL", "ADDRESS_ISSUE", "en")
    st.save(real, AT)

    assert api.get("/play/NDR-REAL").status_code == 404
    assert api.get("/play/DEMO-9999").status_code == 404
    assert api.post("/play/NDR-REAL", data={"text": YES}).status_code == 404


def test_a_reply_runs_the_real_state_machine(client):
    api, st = client
    load(api)

    response = api.post("/play/DEMO-0002", data={"text": YES},
                        follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/play/DEMO-0002"

    conv = st.load("DEMO-0002")
    assert conv["state"] == state.REATTEMPT
    assert conv["outcome"] == state.REATTEMPT
    last = conv["turns"][-1]
    assert last["note"] == "confirmed the read-back"
    assert "book hai" in last["replies"][0], "the customer is told what happened"

    body = api.get("/play/DEMO-0002").text
    assert "POST /shipments/DEMO-AWB-0002/reattempt" in body
    assert "simulated" in body


def test_a_refresh_cannot_send_twice(client):
    api, st = client
    load(api)
    api.post("/play/DEMO-0002", data={"text": YES}, follow_redirects=False)

    after_post = play.customer_turns(st.load("DEMO-0002"))
    api.get("/play/DEMO-0002")
    api.get("/play/DEMO-0002")
    assert play.customer_turns(st.load("DEMO-0002")) == after_post


def test_it_never_reaches_the_delivery_system(client, monkeypatch):
    api, st = client
    from app import main

    def refuse(*args, **kwargs):
        raise AssertionError("the customer channel must not build a TMS client")

    monkeypatch.setattr(main.tms_module, "Tms", refuse)
    load(api)
    assert api.post("/play/DEMO-0002", data={"text": YES},
                    follow_redirects=False).status_code == 303
    assert st.load("DEMO-0002")["state"] == state.REATTEMPT
    assert st.recent_writes(50) == [], "and it reserves no idempotency key"


def test_the_turn_cap_stops_it(client):
    api, st = client
    load(api)
    conv = st.load("DEMO-0002")
    conv["turns"] = [{"at": AT, "customer": "hello", "replies": [], "intent": None,
                      "slots": {}, "guard": None, "note": "", "from": state.CLASSIFY,
                      "to": state.AWAITING_REPLY}] * play.TURN_CAP
    st.save(conv, AT)

    api.post("/play/DEMO-0002", data={"text": YES}, follow_redirects=False)
    assert play.customer_turns(st.load("DEMO-0002")) == play.TURN_CAP
    assert st.load("DEMO-0002")["state"] == state.AWAITING_REPLY, "nothing moved"
    assert f"cap of {play.TURN_CAP} customer turns" in api.get("/play/DEMO-0002").text


def test_an_empty_reply_records_nothing(client):
    api, st = client
    load(api)
    before = play.customer_turns(st.load("DEMO-0002"))
    api.post("/play/DEMO-0002", data={"text": "   "}, follow_redirects=False)
    assert play.customer_turns(st.load("DEMO-0002")) == before


def test_it_cannot_create_a_conversation(client):
    api, st = client
    # No demo rows in the store yet: a POST does not conjure one.
    assert api.post("/play/DEMO-0003", data={"text": YES},
                    follow_redirects=False).status_code == 404
    assert st.load("DEMO-0003") is None


def test_a_finished_conversation_stays_finished(client):
    api, st = client
    load(api)
    assert "This conversation has ended" in api.get("/play/DEMO-0006").text

    before = play.customer_turns(st.load("DEMO-0006"))
    api.post("/play/DEMO-0006", data={"text": "hello again"},
             follow_redirects=False)
    conv = st.load("DEMO-0006")
    assert conv["state"] == state.OPT_OUT
    assert play.customer_turns(conv) == before, "an opt-out records nothing more"


def test_a_message_after_the_booking_goes_to_a_person_not_a_write(client):
    """Confirm in Tamil, then say something else: the booking stands, the
    machine stays quiet, and the message is flagged for the desk instead of
    being dropped."""
    api, st = client
    load(api)
    api.post("/play/DEMO-0003", data={"text": "ஆம், சரி"}, follow_redirects=False)
    assert st.load("DEMO-0003")["state"] == state.REATTEMPT

    api.post("/play/DEMO-0003", data={"text": "actually make it evening"},
             follow_redirects=False)
    conv = st.load("DEMO-0003")
    assert conv["state"] == state.REATTEMPT, "the finished state is not reopened"
    assert conv["turns"][-1]["replies"] == [], "the machine stays quiet"
    assert conv.get("needs_person") is True, "and a person has to see it"
    assert st.recent_writes(50) == []


def test_the_home_page_and_the_list_point_at_it(client):
    api, st = client
    load(api)
    assert "/play/DEMO-0002" in api.get("/").text
    assert "/play/DEMO-0002" in api.get("/conversations").text


def test_the_demo_rows_are_not_touched_by_playing(client):
    """A demo stays a demo: playing it does not put it in the queue or the
    dashboard's numbers."""
    api, st = client
    load(api)
    api.post("/play/DEMO-0002", data={"text": YES}, follow_redirects=False)
    rows = st.recent(50)
    assert all(extras.is_demo(extras.payload_of(row)) for row in rows)
    assert extras.desk_queue(rows, st.recent_writes(50)) == []
