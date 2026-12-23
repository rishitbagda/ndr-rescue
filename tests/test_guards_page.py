"""The guards page: every case, run against the real functions.

The page sits on the open internet with no auth, so the things that matter are
that the cases actually pass, that a row shows the value the function returned
rather than only a tick, that the acceptance cases get through, and that clicking
anything writes nothing and calls no model.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract

REFUSALS = ("sunday", "five-digit-pincode", "devanagari-digits", "refund",
            "discount", "stop", "stop-wasting-my-time", "truncated-address",
            "off-topic")
ACCEPTANCES = ("a-weekday", "valid-pincode")
LIMITATION = "limitation-invented-address"
CASES = REFUSALS + ACCEPTANCES + (LIMITATION,)


def own_row(body, label):
    match = re.search(rf'>{re.escape(label)}</td>\s*<td class="decision">([^<]*)</td>',
                      body)
    return match.group(1) if match else None


def test_every_case_is_on_the_page(client):
    api, _ = client
    response = api.get("/guards")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    for case in CASES:
        assert f'id="case-{case}"' in body
    assert body.count('class="ok">PASS') == len(REFUSALS) + len(ACCEPTANCES)
    assert 'class="bad">FAIL' not in body


def test_a_row_shows_the_input_the_expectation_and_the_answer(client):
    api, _ = client
    body = api.get("/guards").text
    # Three decision cells per row: input, expected, returned.
    assert body.count('class="decision"') == 3 * len(CASES)
    assert "valid_date(" in body
    # Escaped for the page, which is the point: the value is text, not markup.
    assert "[&#x27;pincode&#x27;]" in body
    assert "40001" in body


def test_the_acceptance_cases_get_through(client):
    api, _ = client
    body = api.get("/guards").text
    assert 'id="case-a-weekday"' in body
    assert 'id="case-valid-pincode"' in body
    assert "What it accepts" in body


def test_the_limitation_is_labelled_and_computed(client):
    api, _ = client
    body = api.get("/guards").text
    assert 'id="case-' + LIMITATION + '"' in body
    assert "Known limitation" in body
    assert 'class="note">ACCEPTED' in body
    assert "we check completeness, not existence" in body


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


def test_a_visitor_can_run_their_own_message(client):
    api, _ = client
    body = api.post("/guards", data={"text": "STOP"}).text
    assert own_row(body, "is_stop") == "True"
    assert own_row(body, "is_money_ask") == "False"

    body = api.post("/guards", data={"text": "refund karo, paisa wapas"}).text
    assert own_row(body, "is_money_ask") == "True"


def test_the_typed_message_is_masked(client):
    api, _ = client
    body = api.post("/guards", data={"text": "call me on 9167021521"}).text
    assert own_row(body, "the message, as it is read") == "call me on ********21"


def test_the_page_writes_nothing_and_calls_no_model(client, monkeypatch):
    api, st = client

    def no_model(*args, **kwargs):
        raise AssertionError("the guards page called the model")

    monkeypatch.setattr(extract, "classify", no_model)
    counts = lambda: tuple(
        st.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("conversations", "writes", "suppressed"))
    before = counts()

    assert api.get("/guards").status_code == 200
    assert api.get("/guards?case=off-topic").status_code == 200
    assert api.post("/guards", data={"text": "kal shaam bhej do"}).status_code == 200

    assert counts() == before


def test_the_footer_names_the_build_and_the_time(client, monkeypatch):
    api, _ = client
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef1234567890")
    body = api.get("/guards").text
    assert "commit abcdef1" in body
    assert "rendered " in body

    monkeypatch.delenv("RENDER_GIT_COMMIT")
    assert "commit unknown" in api.get("/guards").text
