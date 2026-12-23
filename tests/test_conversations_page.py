"""The read-only page: it renders what is in the store, newest first, and it
escapes.

The message text on that page is whatever a customer typed, so the test that
matters is the one that puts HTML in a message and checks it comes out inert.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state, store


@pytest.fixture
def page(monkeypatch):
    """A client whose app reads a fresh in-memory store.

    main.py builds its store at import time from the environment, so the
    environment is set before the import and the store is replaced after it.
    """
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_PATH", ":memory:")

    from fastapi.testclient import TestClient
    from app import main

    main.store = store.Store()
    yield TestClient(main.app), main.store


def saved(st, conversation_id, awb, at, message, brand="Wakefit", outcome=None):
    conv = state.new(conversation_id, awb, conversation_id, "ADDRESS_ISSUE", "en",
                     brand=brand)
    conv["last_messages"] = [message]
    conv["outcome"] = outcome
    st.save(conv, at)


def test_the_page_renders_what_is_in_the_store(page):
    client, st = page
    saved(st, "NDR1", "AWB1", "2026-12-23T19:00:00", "Kal aa sakte hain?")
    response = client.get("/conversations")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    for value in ("NDR1", "AWB1", "Wakefit", "INGESTED", "Kal aa sakte hain?"):
        assert value in body


def test_a_message_with_html_in_it_is_shown_not_run(page):
    client, st = page
    saved(st, "NDR2", "AWB2", "2026-12-23T19:00:00",
          '<script>alert("x")</script> & <b>bold</b>')
    body = client.get("/conversations").text
    assert "<script>" not in body
    assert "<b>" not in body
    assert "&lt;script&gt;" in body
    assert "&amp;" in body


def test_the_newest_conversation_comes_first(page):
    client, st = page
    saved(st, "NDR-OLD", "AWB-OLD", "2026-12-23T18:00:00", "older")
    saved(st, "NDR-NEW", "AWB-NEW", "2026-12-23T19:30:00", "newer")
    body = client.get("/conversations").text
    assert body.index("NDR-NEW") < body.index("NDR-OLD")
