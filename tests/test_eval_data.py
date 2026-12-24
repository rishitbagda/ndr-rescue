"""Scoring a file other than the pilot pack.

The 300 are the development set: they have been looked at, fixed against and
explained. A held-out file is the only number that is not self-graded, so the
harness has to score one without changing how it scores the other, and every
result has to say which file it came from.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval"))

import run as harness
import report as reporter


def row(cid, action, turns, language="en", **gold_extra):
    return {
        "conversation_id": cid,
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "language": language,
        "city": "Mumbai",
        "brand": "Bewakoof",
        "customer_turns": turns,
        "gold": {"action": action, **gold_extra},
    }


def write_rows(path, rows):
    with open(path, "w", encoding="utf-8") as handle:
        for r in rows:
            handle.write(json.dumps(r, ensure_ascii=False) + "\n")
    return str(path)


def test_the_default_file_is_still_the_pilot_pack():
    result = harness.score(harness.rules_classify, 2)
    assert result["total"] == 2
    assert result["data"].endswith(os.path.join("data", "pilot",
                                                "sample_conversations.jsonl"))


def test_a_given_file_is_scored_and_named(tmp_path):
    path = write_rows(tmp_path / "heldout.jsonl", [
        row("CONV901", "reattempt", ["kal subah aa jao", "haan sahi hai"],
            language="hinglish"),
        row("CONV902", "opt_out", ["stop messaging me"]),
    ])
    result = harness.score(harness.rules_classify, path=path)
    assert result["total"] == 2
    assert result["data"] == os.path.abspath(path)
    assert result["right"] == 2
    assert result["wrong_actions"] == []


def test_gold_keys_the_harness_does_not_know_are_ignored(tmp_path):
    path = write_rows(tmp_path / "extra.jsonl", [
        row("CONV903", "reattempt", ["kal shaam ko bhej dena", "theek hai"],
            language="hinglish", day_offset=1, slot="evening",
            expected_behaviour="book the next day's evening slot"),
    ])
    result = harness.score(harness.rules_classify, path=path)
    assert result["total"] == 1
    assert result["data"] == os.path.abspath(path)


def test_a_row_with_no_customer_turns_is_scored_not_skipped(tmp_path):
    """No turns means the customer never answered: one reminder, then the desk.
    The harness already drives that clock, so the row is scored like any other.
    """
    path = write_rows(tmp_path / "silent.jsonl", [row("CONV904", "no_reply", [])])
    result = harness.score(harness.rules_classify, path=path)
    assert result["total"] == 1
    assert result["right"] == 1
    assert result["failures"] == []


def test_the_cli_prints_which_file_it_scored(tmp_path, capsys, monkeypatch):
    path = write_rows(tmp_path / "heldout.jsonl", [
        row("CONV905", "opt_out", ["stop messaging me"]),
    ])
    monkeypatch.setattr(sys, "argv",
                        ["run.py", "--extractor", "rules", "--data", path])
    harness.main()
    printed = capsys.readouterr().out
    assert f"data: {os.path.abspath(path)} (1 conversations)" in printed


def test_the_report_goes_to_its_own_file_for_other_data(tmp_path, monkeypatch):
    # Keep the write inside tmp_path: the default path lives in the repo, and a
    # test that drops files into the working tree is a test that dirties it.
    monkeypatch.setattr(reporter, "OUT", str(tmp_path / "report.json"))
    path = write_rows(tmp_path / "heldout.jsonl", [
        row("CONV906", "opt_out", ["stop messaging me"]),
    ])
    result, written = reporter.write(path)
    assert written == reporter.out_for(path)
    assert written.endswith("report-heldout.json")
    assert result["data"] == os.path.abspath(path)
    on_disk = json.load(open(written, encoding="utf-8"))
    assert on_disk["data"] == os.path.abspath(path)
    assert on_disk["extractor"] == "rules"


def test_the_pilot_report_keeps_its_own_path():
    assert reporter.out_for() == reporter.OUT
    assert reporter.out_for(harness.PILOT) == reporter.OUT


def test_the_page_says_which_file_was_scored():
    from app import extras
    assert "Scored file" not in extras.scored_line({})
    line = extras.scored_line({"data": "data/pilot/heldout_gemini.jsonl"})
    assert "data/pilot/heldout_gemini.jsonl" in line
