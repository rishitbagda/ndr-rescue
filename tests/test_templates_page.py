"""The templates page: every string reply.py carries, and no way to drift.

The page is generated from reply.py itself, so this test asserts the two halves
of that claim: every key that exists is on the page, and the page never reaches
for the model.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, reply


def test_every_string_in_reply_py_is_on_the_page(client):
    api, _ = client
    response = api.get("/templates")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    for key in list(reply.TEXT) + list(reply.OPENINGS):
        assert f'id="tpl-{key}"' in body


def test_every_language_reply_py_carries_has_a_column(client):
    api, _ = client
    body = api.get("/templates").text
    for language in reply.LANGUAGES:
        assert f"<th>{language}</th>" in body
    # The Hindi and Tamil strings themselves, not just the header.
    assert reply.TEXT["ask_pincode"]["hi"] in body
    assert reply.TEXT["ask_pincode"]["ta"] in body


def test_the_stages_are_in_reading_order(client):
    api, _ = client
    body = api.get("/templates").text
    order = [body.index(stage) for stage in (
        "Opening, by reason code", "Asking for the next slot",
        "When the answer is not usable", "Reading it back",
        "Closing, by outcome", "Silence")]
    assert order == sorted(order)


def test_the_page_calls_no_model(client, monkeypatch):
    api, _ = client

    def no_model(*args, **kwargs):
        raise AssertionError("the templates page called the model")

    monkeypatch.setattr(extract, "classify", no_model)
    assert api.get("/templates").status_code == 200
