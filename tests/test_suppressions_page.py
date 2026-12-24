"""The compliance page: who asked us to stop, on what words, and when.

The two phrases that look alike are the point. "STOP" suppresses and "stop
wasting my time" does not, so the page has to show both: the rule running on
both, and the store's own rows without inventing one for a case it never had.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

AT = "2026-12-23T10:00:00+05:30"


def opted_out(st, conversation_id, phrase, at=AT, phone="9167021521"):
    conv = state.new(conversation_id, "AWB-" + conversation_id, conversation_id,
                     "CUSTOMER_NOT_REACHABLE", "hinglish", phone=phone,
                     brand="Wakefit")
    conv["state"] = state.OPT_OUT
    conv["outcome"] = state.OPT_OUT
    conv["turns"] = [{"at": at, "customer": phrase, "replies": ["ok"],
                      "intent": None, "slots": {}, "guard": "stop", "note": "",
                      "from": "AWAITING_REPLY", "to": state.OPT_OUT}]
    st.save(conv, at)
    st.suppress(phone, "customer asked to stop", at)
    return conv


def test_an_opt_out_is_listed_with_its_phrase_and_time(client):
    api, st = client
    opted_out(st, "NDR1", "STOP")
    body = api.get("/suppressions").text
    assert "NDR1" in body
    assert "STOP" in body
    assert AT in body
    assert "opted out" in body


def test_the_rule_is_shown_on_both_phrases(client):
    api, _ = client
    body = api.get("/suppressions").text
    assert "stop wasting my time" in body
    assert "not an opt-out: the conversation carries on" in body
    assert "suppresses: no further message, ever" in body


def test_an_angry_message_is_not_on_the_list(client):
    api, st = client
    conv = state.new("NDR2", "AWB-NDR2", "NDR2", "CUSTOMER_NOT_REACHABLE", "hinglish")
    conv["state"] = state.CLOSE_POLITELY
    conv["outcome"] = state.CLOSE_POLITELY
    conv["turns"] = [{"at": AT, "customer": "stop wasting my time", "replies": ["ok"],
                      "intent": None, "slots": {}, "guard": "abuse", "note": "",
                      "from": "AWAITING_REPLY", "to": state.CLOSE_POLITELY}]
    st.save(conv, AT)

    body = api.get("/suppressions").text
    assert "NDR2" not in body
    assert "stop wasting my time" in body, "it appears as the rule, not as a row"


def test_the_list_shows_the_number_masked_until_the_desk_asks(client, monkeypatch):
    api, st = client
    opted_out(st, "NDR1", "STOP")
    body = api.get("/suppressions").text
    assert "9167021521" not in body
    assert "********21" in body

    monkeypatch.setenv("DESK_KEY", "a-desk-key")
    desk_body = api.get("/suppressions", params={"key": "a-desk-key"}).text
    assert "9167021521" in desk_body


def test_an_empty_store_says_so_instead_of_inventing_a_row(client):
    api, _ = client
    body = api.get("/suppressions").text
    assert "No conversation in this store has ended in an opt-out" in body
    assert "The list is empty" in body


def test_a_suppressed_conversation_shows_why_it_stayed_quiet(client):
    api, st = client
    conv = state.new("NDR3", "AWB-NDR3", "NDR3", "CUSTOMER_NOT_REACHABLE", "en")
    conv["state"] = state.SUPPRESSED
    conv["turns"] = [{"at": AT, "customer": None, "replies": [],
                      "intent": None, "slots": {}, "guard": None,
                      "note": "customer opted out earlier",
                      "from": state.INGESTED, "to": state.SUPPRESSED}]
    st.save(conv, AT)
    body = api.get("/suppressions").text
    assert "NDR3" in body
    assert "customer opted out earlier" in body
    assert "stayed quiet" in body
