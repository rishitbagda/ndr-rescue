"""The demo button: six synthetic conversations, and every guard around them.

The deployed store is empty on purpose, which leaves a judge looking at a blank
page. The button fixes that without turning the console into something that
pretends: the rows are marked, they never touch the delivery system, they are
not in the queue and they are not in the dashboard's numbers.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras, state

AT = "2026-12-23T10:00:00+05:30"


def test_the_button_loads_six_marked_conversations(client):
    api, st = client
    response = api.post("/conversations/demo", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/conversations?demo=loaded"

    rows = st.recent(50)
    assert len(rows) == 6
    assert all(extras.is_demo(extras.payload_of(row)) for row in rows)


def test_pressing_it_twice_adds_nothing(client):
    api, st = client
    api.post("/conversations/demo")
    first = {row["conversation_id"] for row in st.recent(50)}
    api.post("/conversations/demo")
    second = {row["conversation_id"] for row in st.recent(50)}
    assert first == second == set(extras.DEMO_IDS)


def test_the_button_never_calls_the_delivery_system(client, monkeypatch):
    api, st = client
    from app import main

    def refuse(api_key):
        raise AssertionError("the demo must not construct a TMS client")

    monkeypatch.setattr(main.tms_module, "Tms", refuse)
    assert api.post("/conversations/demo", follow_redirects=False).status_code == 303
    assert st.recent_writes(50) == [], "and it reserves no idempotency key"


def test_the_list_marks_them_and_says_what_they_are(client):
    api, st = client
    api.post("/conversations/demo")
    body = api.get("/conversations?demo=loaded").text
    assert "Load or reset the demo conversations" in body
    assert "Reset the 6 demo conversations to their starting point." in body
    assert "synthetic" in body
    assert body.count('<span class="outcome">demo</span>') == 6, "one tag per row"


def test_the_dashboard_leaves_them_out_of_its_numbers(client):
    api, st = client
    api.post("/conversations/demo")

    real = state.new("NDR-REAL", "AWB-REAL", "NDR-REAL", "ADDRESS_ISSUE", "en")
    real["state"] = state.AWAITING_REPLY
    st.save(real, AT)

    body = api.get("/dashboard").text
    assert "6 demo conversations in the store are left out" in body
    assert "holds 1 conversation" in body


def test_the_queue_leaves_them_out(client):
    api, st = client
    api.post("/conversations/demo")
    queue = extras.desk_queue(st.recent(50), st.recent_writes(50))
    assert queue == [], "a demo is not work for the desk"


def test_they_are_masked_like_anything_else(client):
    api, st = client
    api.post("/conversations/demo")
    body = api.get("/conversations").text
    assert "9100000001" not in body
