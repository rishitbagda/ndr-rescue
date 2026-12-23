"""A provider that rejects response_format must not cost us every reply."""
import datetime as dt
import json
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract

TODAY = dt.date(2026, 12, 22)


def test_retries_without_response_format_on_a_400():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append("response_format" in body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "unsupported parameter"})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": json.dumps({"intent": "reattempt",
                                   "slots": {"date": "2026-12-24",
                                             "slot": "evening"}})}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler),
                          base_url="https://x/v1")
    got = extract.classify("kal shaam", TODAY, client=client)
    assert seen == [True, False]
    assert got["intent"] == "reattempt"


def test_a_second_failure_still_degrades_to_unknown():
    def handler(request):
        return httpx.Response(400, json={"error": "nope"})

    client = httpx.Client(transport=httpx.MockTransport(handler),
                          base_url="https://x/v1")
    assert extract.classify("x", TODAY, client=client)["intent"] == "unknown"
