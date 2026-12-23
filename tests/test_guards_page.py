"""The guards page: every nasty case, run against the real functions.

The page sits on the open internet with no auth, so the two things that matter
are that every case actually passes and that clicking anything writes nothing
and calls no model.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract

CASES = ("sunday", "five-digit-pincode", "devanagari-digits", "refund",
         "discount", "stop", "stop-wasting-my-time", "truncated-address",
         "off-topic")


def test_every_case_is_on_the_page_and_passes(client):
    api, _ = client
    response = api.get("/guards")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    for case in CASES:
        assert f'id="case-{case}"' in body
    assert body.count('class="ok">PASS') == len(CASES)
    assert 'class="bad">FAIL' not in body


def test_one_case_can_be_run_on_its_own(client):
    api, _ = client
    body = api.get("/guards?case=stop").text
    assert 'id="case-stop"' in body
    assert 'id="case-sunday"' not in body


def test_an_unknown_case_falls_back_to_all_of_them(client):
    api, _ = client
    body = api.get("/guards?case=not-a-case").text
    for case in CASES:
        assert f'id="case-{case}"' in body


def test_the_page_writes_nothing_and_calls_no_model(client, monkeypatch):
    api, st = client

    def no_model(*args, **kwargs):
        raise AssertionError("the guards page called the model")

    monkeypatch.setattr(extract, "classify", no_model)
    before = (st.conn.execute("SELECT count(*) FROM conversations").fetchone()[0],
              st.conn.execute("SELECT count(*) FROM writes").fetchone()[0],
              st.conn.execute("SELECT count(*) FROM suppressed").fetchone()[0])

    assert api.get("/guards").status_code == 200
    assert api.get("/guards?case=off-topic").status_code == 200

    after = (st.conn.execute("SELECT count(*) FROM conversations").fetchone()[0],
             st.conn.execute("SELECT count(*) FROM writes").fetchone()[0],
             st.conn.execute("SELECT count(*) FROM suppressed").fetchone()[0])
    assert after == before
