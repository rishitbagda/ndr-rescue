"""The desk queue: who needs a person, and why, oldest first.

The page is read-only by design, so the tests check the two ways in (a handover
and a write that did not confirm), the order, and that nothing on the page can
change a conversation.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

EARLY = "2026-12-23T09:00:00+05:30"
LATE = "2026-12-23T12:00:00+05:30"


def handover(st, conversation_id, at, why, state_name=None):
    conv = state.new(conversation_id, "AWB-" + conversation_id, conversation_id,
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone="9167021521",
                     brand="Wakefit")
    conv["state"] = state_name or state.HUMAN_TAKEOVER
    conv["timeline"] = [{"at": at, "event": "handoff", "from": "CLASSIFY",
                         "to": state.HUMAN_TAKEOVER, "why": why}]
    conv["turns"] = [{"at": at, "customer": "pata nahi", "replies": ["Noted."],
                      "intent": "unknown", "slots": {}, "guard": None,
                      "note": "", "from": "CLASSIFY", "to": state.HUMAN_TAKEOVER}]
    st.save(conv, at)
    return conv


def test_a_handover_is_on_the_queue_with_its_reason(client):
    api, st = client
    handover(st, "NDR1", EARLY, "still unclassified")
    body = api.get("/queue").text
    assert "NDR1" in body
    assert "still unclassified" in body
    assert "1 conversations need a person" in body


def test_a_write_that_did_not_confirm_is_on_the_queue(client):
    api, st = client
    handover(st, "NDR2", EARLY, "", state_name=state.HUMAN_TAKEOVER)
    key, _ = st.reserve("AWB-NDR2", "reattempt", {"date": "2026-12-24"}, EARLY)
    st.finish(key, "unknown", {"timeout": True}, EARLY)
    body = api.get("/queue").text
    assert "did not confirm" in body


def test_the_queue_is_oldest_first(client):
    api, st = client
    handover(st, "NDR-LATE", LATE, "still unclassified")
    handover(st, "NDR-EARLY", EARLY, "still unclassified")
    body = api.get("/queue").text
    assert body.index("NDR-EARLY") < body.index("NDR-LATE")


def test_a_settled_conversation_is_not_on_the_queue(client):
    api, st = client
    conv = state.new("NDR-DONE", "AWB-DONE", "NDR-DONE", "CUSTOMER_NOT_REACHABLE", "en")
    conv["state"] = state.REATTEMPT
    conv["outcome"] = state.REATTEMPT
    st.save(conv, EARLY)
    body = api.get("/queue").text
    assert "NDR-DONE" not in body
    assert "Nothing is waiting for a person" in body


def test_the_page_has_no_way_to_change_anything(client):
    api, st = client
    handover(st, "NDR1", EARLY, "still unclassified")
    body = api.get("/queue").text
    assert "<form" not in body
    assert "<button" not in body
