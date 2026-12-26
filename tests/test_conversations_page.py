"""The read-only page: it renders what is in the store, newest first, and it
escapes.

The message text on that page is whatever a customer typed, so the test that
matters is the one that puts HTML in a message and checks it comes out inert.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras, state


def saved(st, conversation_id, awb, at, message, brand="Wakefit", outcome=None):
    conv = state.new(conversation_id, awb, conversation_id, "ADDRESS_ISSUE", "en",
                     brand=brand)
    conv["last_messages"] = [message]
    conv["outcome"] = outcome
    st.save(conv, at)


# A letter-bearing AWB, because a digit-only one passes the phone mask by
# accident: that is how a full shipment id survived on this page twice.
AWB = "DLV583F100003"


def test_the_page_renders_what_is_in_the_store(client):
    api, st = client
    saved(st, "NDR1", AWB, "2026-12-23T19:00:00", "Kal aa sakte hain?")
    response = api.get("/conversations")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    for value in ("NDR1", "Wakefit", "INGESTED", "Kal aa sakte hain?"):
        assert value in body
    assert AWB not in body, "the list does not print a full shipment id"
    assert extras.mask_id(AWB) in body, "it prints the last four characters"


def test_the_desk_key_shows_the_real_awb_on_the_list(client, monkeypatch):
    api, st = client
    monkeypatch.setenv("DESK_KEY", "desk-key-for-the-test")
    saved(st, "NDR1", AWB, "2026-12-23T19:00:00", "Kal aa sakte hain?")
    body = api.get("/conversations", params={"key": "desk-key-for-the-test"}).text
    assert AWB in body


def test_a_message_with_html_in_it_is_shown_not_run(client):
    api, st = client
    saved(st, "NDR2", "AWB2", "2026-12-23T19:00:00",
          '<script>alert("x")</script> & <b>bold</b>')
    body = api.get("/conversations").text
    assert "<script>" not in body
    assert "<b>" not in body
    assert "&lt;script&gt;" in body
    assert "&amp;" in body


def test_the_newest_conversation_comes_first(client):
    api, st = client
    saved(st, "NDR-OLD", "AWB-OLD", "2026-12-23T18:00:00", "older")
    saved(st, "NDR-NEW", "AWB-NEW", "2026-12-23T19:30:00", "newer")
    body = api.get("/conversations").text
    assert body.index("NDR-NEW") < body.index("NDR-OLD")


def test_a_phone_number_in_a_message_is_masked(client):
    api, st = client
    saved(st, "NDR3", "AWB3", "2026-12-23T19:00:00",
          "Call me on 9167021521 before coming")
    body = api.get("/conversations").text
    assert "9167021521" not in body
    assert "********21" in body


def test_an_address_message_is_not_shown(client):
    api, st = client
    saved(st, "NDR4", "AWB4", "2026-12-23T19:00:00",
          "Flat 302, Green Park, near the temple, 110016")
    body = api.get("/conversations").text
    assert "Green Park" not in body
    assert "110016" not in body
    assert "[address message, not shown]" in body
