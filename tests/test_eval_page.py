"""The evaluation page: it renders the committed artifact and never runs it.

Replaying 300 conversations inside a request would time out or kill a 512 MB
instance, so the page must be a file read. These tests check the file read, the
numbers it shows, and what it says when there is no file.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras

REPORT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "eval", "report.json")


def report():
    with open(REPORT, encoding="utf-8") as handle:
        return json.load(handle)


def test_the_artifact_is_committed_and_complete():
    data = report()
    for key in ("total", "right", "accuracy", "confusion", "by_language",
                "wrong_actions", "safe_handoffs", "waiting", "failures",
                "generated_at", "extractor"):
        assert key in data, key
    assert data["total"] == 300
    assert data["extractor"] == "rules"


def test_the_page_shows_the_numbers_from_the_file(client):
    api, _ = client
    data = report()
    body = api.get("/eval").text
    assert f'{data["right"]}/{data["total"]}' in body
    assert f'{100.0 * data["accuracy"]:.1f}%' in body
    assert "wrong actions" in body.lower()
    assert "safe handoffs" in body.lower()
    for language in data["by_language"]:
        assert language in body


def test_every_failure_is_listed_with_its_turns(client):
    api, _ = client
    data = report()
    body = api.get("/eval").text
    assert f"The {len(data['failures'])} failures" in body
    first = data["failures"][0]
    assert first["id"] in body
    assert first["turns"][0][:20] in body


def test_the_page_does_not_run_the_harness(client, monkeypatch):
    api, _ = client
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "harness_for_the_test", os.path.join(os.path.dirname(REPORT), "run.py"))
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)

    def no_running(*args, **kwargs):
        raise AssertionError("the /eval page ran the harness")

    monkeypatch.setattr(harness, "score", no_running)
    assert api.get("/eval").status_code == 200


def test_a_missing_artifact_says_how_to_make_one(client, monkeypatch):
    api, _ = client
    monkeypatch.setattr(extras, "REPORT_PATH", "/tmp/there-is-no-report-here.json")
    body = api.get("/eval").text
    assert "python eval/report.py" in body
    assert "No report has been generated yet" in body
