import datetime as dt
import json
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract

TODAY = dt.date(2026, 12, 22)


def stub(content, status=200):
    def handler(request):
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x/v1")


def test_masks_phone_and_email():
    masked = extract.mask("call me on 9167021521 or mail a@b.com")
    assert "9167021521" not in masked
    assert "a@b.com" not in masked


def test_reads_a_clean_answer():
    c = stub(json.dumps({
        "intent": "reattempt",
        "slots": {"date": "2026-12-24", "slot": "evening"},
        "language": "hinglish", "script": "latin",
    }))
    got = extract.classify("parso shaam", TODAY, client=c)
    assert got["intent"] == "reattempt"
    assert got["slots"] == {"date": "2026-12-24", "slot": "evening"}
    assert got["language"] == "hinglish"


def test_unknown_intent_is_coerced():
    c = stub(json.dumps({"intent": "refund_now", "slots": {}}))
    assert extract.classify("x", TODAY, client=c)["intent"] == "unknown"


def test_garbage_is_unknown():
    c = stub("not json at all")
    assert extract.classify("x", TODAY, client=c)["intent"] == "unknown"


def test_http_failure_is_unknown():
    c = stub("", status=500)
    assert extract.classify("x", TODAY, client=c)["intent"] == "unknown"


def test_unknown_slot_keys_are_dropped():
    c = stub(json.dumps({"intent": "reattempt",
                         "slots": {"date": "2026-12-24", "mood": "happy"}}))
    got = extract.classify("x", TODAY, client=c)
    assert "mood" not in got["slots"]


def test_phone_number_never_reaches_the_prompt():
    seen = {}

    def handler(request):
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    c = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x/v1")
    extract.classify("my number is 9167021521", TODAY, client=c)
    assert "9167021521" not in seen["body"]
