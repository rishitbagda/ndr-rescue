"""The evaluator's endpoints, and the switch that takes them away.

They are the only two routes that can start a conversation or move one, so a
deployment that should not be drivable from outside turns them off with one
variable. On by default, because a fresh checkout has to answer the grader with
no configuration at all - which is also why the switch is a plain environment
variable and not something a request can set.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

AT = "2026-12-23T10:00:00+05:30"


def a_conversation(st):
    conv = state.new("NDR-HOOK", "DLV-HOOK", "NDR-HOOK", "CUSTOMER_NOT_REACHABLE",
                     "hinglish", phone="9167021521", brand="Wakefit")
    st.save(conv, AT)
    return conv


def test_the_endpoints_answer_by_default(client, monkeypatch):
    """With nothing set, the hook is on: the request reaches the handler, which
    fails on the missing TMS base URL rather than on a 404."""
    api, st = client
    monkeypatch.delenv("EVAL_HOOKS", raising=False)
    monkeypatch.delenv("TMS_BASE_URL", raising=False)

    response = api.post("/api/eval/conversations",
                        json={"awb": "DLV-ANY", "tms_api_key": "test-key"})
    assert response.status_code == 500
    assert "TMS_BASE_URL" in response.json()["detail"]


@pytest.mark.parametrize("value", ["0", "false", "FALSE", "no", "off", " off "])
def test_the_switch_takes_both_endpoints_away(client, monkeypatch, value):
    api, st = client
    conv = a_conversation(st)
    monkeypatch.setenv("EVAL_HOOKS", value)

    opened = api.post("/api/eval/conversations",
                      json={"awb": "DLV-HOOK", "tms_api_key": "test-key"})
    assert opened.status_code == 404
    assert opened.json()["detail"] == "not found"

    replied = api.post(f"/api/eval/conversations/{conv['conversation_id']}/messages",
                       json={"text": "kal bhej do"})
    assert replied.status_code == 404
    assert replied.json()["detail"] == "not found"


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", ""])
def test_anything_else_leaves_it_on(client, monkeypatch, value):
    api, st = client
    monkeypatch.setenv("EVAL_HOOKS", value)
    response = api.post("/api/eval/conversations", json={"awb": "DLV-ANY"})
    assert response.status_code in (400, 422)


def test_the_switch_does_not_touch_the_pages(client, monkeypatch):
    """A deployment that turns the hook off still has a console and a desk."""
    api, st = client
    a_conversation(st)
    monkeypatch.setenv("EVAL_HOOKS", "0")
    assert api.get("/conversations").status_code == 200
    assert api.get("/dashboard").status_code == 200
    assert api.get("/queue").status_code == 200
    assert api.get("/").status_code == 200


def test_a_switched_off_endpoint_moves_nothing(client, monkeypatch):
    """The conversation is exactly where it was: a 404 is not a partial turn."""
    api, st = client
    conv = a_conversation(st)
    before = st.load(conv["conversation_id"])
    monkeypatch.setenv("EVAL_HOOKS", "0")
    api.post(f"/api/eval/conversations/{conv['conversation_id']}/messages",
             json={"text": "kal bhej do"})
    after = st.load(conv["conversation_id"])
    assert after["state"] == before["state"]
    assert after.get("turns", []) == before.get("turns", [])
