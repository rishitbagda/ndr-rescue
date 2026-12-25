"""The CSV export: the allowlisted columns, and nothing that identifies a home.

The payload holds the customer's phone number and the address slots. The export
is the one way conversations leave the app in bulk, so this test is mostly about
what must not be in the file.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state


def saved(st, conversation_id, at, message="Kal aa sakte hain?", brand="Wakefit",
          outcome=None, language="hinglish", phone="9167021521"):
    conv = state.new(conversation_id, "AWB-" + conversation_id, conversation_id,
                     "ADDRESS_ISSUE", language, phone=phone, brand=brand)
    conv["last_messages"] = [message]
    conv["outcome"] = outcome
    st.save(conv, at)


def test_the_header_is_the_allowlist(client):
    api, st = client
    saved(st, "NDR1", "2026-12-23T19:00:00")
    response = api.get("/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert response.text.splitlines()[0] == (
        "conversation_id,awb,brand,state,outcome,language,updated")


def test_one_row_per_conversation_newest_first(client):
    api, st = client
    saved(st, "NDR-OLD", "2026-12-23T18:00:00")
    saved(st, "NDR-NEW", "2026-12-23T19:30:00", outcome="reattempt")
    lines = api.get("/export.csv").text.splitlines()
    assert len(lines) == 3
    # The AWB identifies a customer's parcel, so it is masked without the desk
    # key, the same way the pages mask it. The desk sees the real one.
    assert lines[1].startswith("NDR-NEW,*******-NEW,Wakefit,INGESTED,reattempt,hinglish,")
    assert lines[2].startswith("NDR-OLD,")


def test_the_desk_key_shows_the_real_awb(client, monkeypatch):
    api, st = client
    monkeypatch.setenv("DESK_KEY", "desk-key-for-the-test")
    saved(st, "NDR-NEW", "2026-12-23T19:30:00", outcome="reattempt")
    body = api.get("/export.csv", params={"key": "desk-key-for-the-test"}).text
    assert "AWB-NDR-NEW" in body


def test_the_customers_phone_number_is_not_in_the_file(client):
    api, st = client
    saved(st, "NDR2", "2026-12-23T19:00:00", message="Call me on 9167021521")
    body = api.get("/export.csv").text
    assert "9167021521" not in body
    assert "phone" not in body.splitlines()[0]


def test_an_empty_store_is_a_header_and_nothing_else(client):
    api, _ = client
    assert api.get("/export.csv").text.splitlines() == [
        "conversation_id,awb,brand,state,outcome,language,updated"]
