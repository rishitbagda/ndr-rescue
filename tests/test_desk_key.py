"""The desk key: masked for everyone, everything for the desk.

The pages carry customer data, so the tests that matter are the ones that say a
missing or wrong key leaves them masked, that a wrong key is not an error, and
that the key itself never reaches the browser.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

KEY = "desk-test-key-not-the-real-one"
PHONE = "9167021521"
ADDRESS = "Flat 302, Green Park, near the temple, 110016"


@pytest.fixture
def desk_key(monkeypatch):
    monkeypatch.setenv("DESK_KEY", KEY)
    return KEY


def saved(st, conversation_id="NDR1", message="Call me on " + PHONE):
    conv = state.new(conversation_id, "AWB-" + conversation_id, conversation_id,
                     "ADDRESS_ISSUE", "hinglish", phone=PHONE, brand="Wakefit")
    conv["last_messages"] = [message]
    st.save(conv, "2026-12-23T19:00:00")


def test_with_no_key_configured_the_page_says_so(client):
    api, st = client
    saved(st)
    body = api.get("/conversations").text
    assert PHONE not in body
    assert "No desk key is configured" in body


def test_a_configured_key_leaves_a_stranger_masked(client, desk_key):
    api, st = client
    saved(st)
    body = api.get("/conversations").text
    assert PHONE not in body
    assert "No desk key is configured" not in body


def test_the_right_key_shows_the_phone_and_sets_a_short_lived_cookie(client, desk_key):
    api, st = client
    saved(st)
    response = api.get("/conversations", params={"key": KEY})
    assert PHONE in response.text
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 1
    assert "desk=" in cookies[0]
    assert KEY not in cookies[0], "the key itself must not be in the cookie"
    assert "HttpOnly" in cookies[0]
    max_age = int(cookies[0].split("Max-Age=")[1].split(";")[0])
    assert 0 < max_age <= 8 * 60 * 60


def test_the_cookie_is_enough_for_the_next_page(client, desk_key):
    api, st = client
    saved(st)
    api.get("/conversations", params={"key": KEY})
    assert PHONE in api.get("/conversations").text


def test_a_wrong_key_is_the_masked_page_not_an_error(client, desk_key):
    api, st = client
    saved(st)
    response = api.get("/conversations", params={"key": "not-the-key"})
    assert response.status_code == 200
    assert PHONE not in response.text
    assert response.headers.get_list("set-cookie") == []


def test_the_address_message_is_hidden_until_the_desk_asks(client, desk_key):
    api, st = client
    saved(st, message=ADDRESS)
    assert "Green Park" not in api.get("/conversations").text
    body = api.get("/conversations", params={"key": KEY}).text
    assert "Green Park" in body


def test_the_csv_has_the_same_header_and_no_phone_in_either_view(client, desk_key):
    api, st = client
    saved(st)
    masked = api.get("/export.csv").text
    unlocked = api.get("/export.csv", params={"key": KEY}).text
    assert PHONE not in masked
    assert PHONE not in unlocked, "the export has no phone column at all"
    assert masked.splitlines()[0] == unlocked.splitlines()[0]


def test_the_desk_sees_an_unmasked_value_in_the_csv(client, desk_key):
    # A phone number inside an allowlisted column: masked for a stranger, shown
    # to the desk. The customer's own number is never a column.
    api, st = client
    saved(st, conversation_id="NDR-" + PHONE)
    assert PHONE not in api.get("/export.csv").text
    assert PHONE in api.get("/export.csv", params={"key": KEY}).text


def test_the_csv_needs_the_same_key(client, desk_key):
    api, st = client
    saved(st, conversation_id="NDR-" + PHONE)
    assert PHONE not in api.get("/export.csv", params={"key": "nope"}).text


def test_every_page_is_noindex(client):
    api, _ = client
    for path in ("/conversations", "/guards", "/templates"):
        body = api.get(path).text
        assert '<meta name="robots" content="noindex, nofollow">' in body, path
