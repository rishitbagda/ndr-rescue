"""The ops console's filters: state, language, brand, and a search box.

M5 asks for a live list with filters, and the brief's ops console is the screen
Ritu's team works from. The filters are query parameters and a GET form, so a
filtered view is a URL, works with no JavaScript, and cannot be broken by a script
that fails to load.

Filtering must never change the masking: the same rows are filtered and then
rendered the same way, so a filter cannot be used to see more than the key allows.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras, state

AT = "2026-12-23T10:00:00+05:30"


def make(st, conversation_id, awb, language, brand, state_name, phone="9167021521"):
    conv = state.new(conversation_id, awb, conversation_id,
                     "CUSTOMER_NOT_REACHABLE", language, phone=phone, brand=brand)
    conv["state"] = state_name
    conv["turns"] = [{"at": AT, "customer": "kal shaam bhej do",
                      "replies": ["Theek hai."], "intent": "reattempt",
                      "slots": {}, "guard": None, "note": "",
                      "from": "AWAITING_REPLY", "to": state_name}]
    conv["last_messages"] = ["Theek hai, call me on 9167021521."]
    st.save(conv, AT)
    return conv


def seed(st):
    make(st, "NDR-A", "DLV-A-1", "hinglish", "Wakefit", state.AWAITING_REPLY)
    make(st, "NDR-B", "DLV-B-1", "hi", "Wakefit", state.HUMAN_TAKEOVER)
    make(st, "NDR-C", "DLV-C-1", "ta", "Plum", state.REATTEMPT)
    make(st, "NDR-D", "DLV-D-1", "en", "Bewakoof", state.NO_REPLY)


def test_no_filter_shows_everything(client):
    api, st = client
    seed(st)
    body = api.get("/conversations").text
    assert "4 in the store" in body
    for cid in ("NDR-A", "NDR-B", "NDR-C", "NDR-D"):
        assert cid in body


def test_filter_by_state(client):
    api, st = client
    seed(st)
    body = api.get(f"/conversations?state={state.HUMAN_TAKEOVER}").text
    assert "NDR-B" in body
    assert "NDR-A" not in body
    assert "1 of 4 shown" in body
    assert "state HUMAN_TAKEOVER" in body


def test_filter_by_language(client):
    api, st = client
    seed(st)
    body = api.get("/conversations?language=ta").text
    assert "NDR-C" in body
    assert "NDR-A" not in body
    assert "language ta" in body


def test_filter_by_brand_is_a_case_insensitive_substring(client):
    api, st = client
    seed(st)
    body = api.get("/conversations?brand=wake").text
    assert "NDR-A" in body and "NDR-B" in body
    assert "NDR-C" not in body
    assert "2 of 4 shown" in body


def test_search_matches_the_awb_and_the_conversation_id(client):
    api, st = client
    seed(st)
    assert "NDR-D" in api.get("/conversations?q=NDR-D").text
    assert "NDR-D" in api.get("/conversations?q=dlv-d-1").text
    body = api.get("/conversations?q=nothing-like-this").text
    assert "Nothing matches that filter" in body


def test_filters_combine(client):
    api, st = client
    seed(st)
    body = api.get("/conversations?brand=Wakefit&language=hi").text
    assert "NDR-B" in body
    assert "NDR-A" not in body
    assert "1 of 4 shown" in body


def test_the_form_is_a_get_form_with_no_javascript(client):
    api, st = client
    seed(st)
    body = api.get("/conversations").text
    assert '<form method="get" action="/conversations"' in body
    assert "<script" not in body.lower()
    for name in ('name="state"', 'name="language"', 'name="brand"', 'name="q"'):
        assert name in body


def test_a_filtered_page_keeps_the_masking(client, monkeypatch):
    """A filter is not a way to see more. The same rows are filtered and then
    rendered the same way, so a phone number in a message stays masked on a
    filtered page and only the desk key shows it."""
    api, st = client
    seed(st)
    body = api.get("/conversations?state=AWAITING_REPLY").text
    assert "NDR-A" in body
    assert "9167021521" not in body

    monkeypatch.setenv("DESK_KEY", "a-desk-key")
    desk_body = api.get("/conversations?state=AWAITING_REPLY",
                        params={"key": "a-desk-key"}).text
    assert "NDR-A" in desk_body
    assert "9167021521" in desk_body


def test_the_filter_rejects_a_state_that_is_not_real(client):
    api, st = client
    seed(st)
    body = api.get("/conversations?state=NOT_A_STATE").text
    assert "Nothing matches that filter" in body
    assert "NDR-A" not in body


def test_apply_filters_works_on_rows_without_a_payload(client):
    api, st = client
    rows = [{"conversation_id": "X", "awb": "A", "state": "OPENING_SENT",
             "payload": "not json"}]
    assert extras.apply_filters(rows, state_filter="OPENING_SENT") == rows
    assert extras.apply_filters(rows, brand="anything") == []
