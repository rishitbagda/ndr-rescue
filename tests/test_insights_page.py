"""The insights page: the committed aggregate, and no drift from the raw pack.

The page renders a file, so the test that matters is that the file still says
what the 2,000 events say. It recomputes the aggregate from the raw pack and
compares.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGGREGATE = os.path.join(ROOT, "data", "pilot", "insights.json")


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def test_the_aggregate_still_matches_the_raw_pack():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import insights

    fresh = insights.build()
    committed = load(AGGREGATE)
    for field in ("total", "by_reason_code", "by_brand", "by_city"):
        assert committed[field] == fresh[field], (
            f"{field} has drifted from data/pilot/ndr_events.jsonl; "
            "run python scripts/insights.py")


def test_the_page_shows_the_three_breakdowns(client):
    api, _ = client
    data = load(AGGREGATE)
    body = api.get("/insights").text
    assert f"{data['total']} failed-delivery events" in body
    for title in ("By reason code", "By brand", "By city"):
        assert title in body
    top_reason = data["by_reason_code"][0]
    assert top_reason["name"] in body
    assert str(top_reason["count"]) in body
    assert data["by_brand"][0]["name"] in body
    assert data["by_city"][0]["name"] in body


def test_the_page_says_it_reads_an_aggregate(client):
    api, _ = client
    body = api.get("/insights").text
    assert "python scripts/insights.py" in body
    assert "does not parse the raw file on a request" in body


def test_a_missing_aggregate_says_how_to_make_one(client, monkeypatch):
    api, _ = client
    monkeypatch.setattr(extras, "INSIGHTS_PATH", "/tmp/there-are-no-insights.json")
    body = api.get("/insights").text
    assert "python scripts/insights.py" in body
