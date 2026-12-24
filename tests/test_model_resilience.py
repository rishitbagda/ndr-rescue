"""A provider that says "not now" must not cost the customer a person.

On 24 December the deployed service read every message as unreadable while the
provider was answering from a laptop in under a second. The causes worth
defending against are a rate limit, a busy provider, and one model having a bad
day, and each has a layer here: two short waits, then a second model in the same
family, then - only then - `unknown`.
"""
import datetime as dt
import json
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, state, tms

TODAY = dt.date(2026, 12, 22)
AT = "2026-12-22T12:00:00+05:30"

GOOD = json.dumps({"intent": "reattempt",
                   "slots": {"date": "2026-12-23", "slot": "evening"}})


def client_with(handler):
    return httpx.Client(transport=httpx.MockTransport(handler),
                        base_url="https://x/v1")


def answer():
    return httpx.Response(200, json={"choices": [{"message": {"content": GOOD}}]})


def test_a_429_moves_on_to_the_next_model_without_waiting(monkeypatch):
    """The provider allows fifteen requests a minute, so a 429 will not clear in
    any wait we can afford. The next model is a different bucket and answers."""
    waits = []
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: waits.append(seconds))
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.1-flash-lite")
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["model"])
        if seen[-1] == "gemini-3.5-flash-lite":
            return httpx.Response(429, json={"error": "rate limited"})
        return answer()

    got = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                           client=client_with(handler))
    assert got["intent"] == "reattempt"
    assert got["model"] == "gemini-3.1-flash-lite"
    assert seen == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"], \
        "one try on the limited model, then straight to the next"
    assert waits == [], "no waiting on a bucket that cannot refill in time"


def test_two_503s_still_end_in_an_answer(monkeypatch):
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: None)
    seen = []

    def handler(request):
        seen.append(1)
        if len(seen) < 3:
            return httpx.Response(503)
        return answer()

    got = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                           client=client_with(handler))
    assert got["intent"] == "reattempt"
    assert len(seen) == 3


def test_a_model_that_stays_busy_hands_over_to_the_fallback(monkeypatch):
    """One model having a bad day is not the customer's problem."""
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.5-flash")
    asked = []

    def handler(request):
        name = json.loads(request.content)["model"]
        asked.append(name)
        if name == "gemini-3.5-flash-lite":
            return httpx.Response(429, json={"error": "quota"})
        return answer()

    got = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                           client=client_with(handler))
    assert got["intent"] == "reattempt"
    assert got["slots"] == {"date": "2026-12-23", "slot": "evening"}
    assert got["model"] == "gemini-3.5-flash"
    assert got["model_fallback"] is True
    assert asked.count("gemini-3.5-flash-lite") == 1, "a 429 is not retried"
    assert asked.count("gemini-3.5-flash") == 1


def test_the_configured_model_is_not_called_a_fallback(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.5-flash")
    got = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                           client=client_with(lambda request: answer()))
    assert got["model"] == "gemini-3.5-flash-lite"
    assert "model_fallback" not in got


def test_nothing_answering_is_reported_not_hidden(monkeypatch):
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.5-flash,gemini-3.1-flash-lite")

    got = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                           client=client_with(lambda request: httpx.Response(429)))
    assert got["intent"] == "unknown"
    assert got["model_error"]["status"] == 429
    assert got["model_error"]["tried"] == ["gemini-3.5-flash-lite",
                                           "gemini-3.5-flash",
                                           "gemini-3.1-flash-lite"]


def test_the_fallbacks_are_only_used_inside_one_family(monkeypatch):
    """A model name from another vendor would 404 on every call."""
    monkeypatch.delenv("LLM_FALLBACK_MODELS", raising=False)
    assert extract.model_chain("gemini-3.5-flash-lite") == [
        "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]
    assert extract.model_chain("gpt-4o-mini") == ["gpt-4o-mini"]


# --- the turn, not just the reader -------------------------------------------

NDR = {
    "ndr_id": "NDRRESIL0001",
    "awb": "DLVRESIL10000",
    "brand": "Wakefit",
    "reason_code": "CUSTOMER_NOT_REACHABLE",
    "cod_amount": 399,
    "customer": {"name": "Kavya", "phone": "9167021521", "preferred_language": None},
    "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
}


class FakeTms:
    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit"}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, awb, payload, key):
        return tms.Result(200, {"ok": True, "booked": "2026-12-23"}, 1, True)

    reattempt = _write
    address = _write
    payment_mode = _write
    rto = _write

    def opt_out(self, awb, key):
        return self._write(awb, {}, key)


def test_a_turn_read_by_the_fallback_says_so_on_the_page(client, monkeypatch):
    api, st = client
    monkeypatch.setattr(extract, "classify", lambda *a, **k: {
        "intent": "reattempt", "slots": {"date": "2026-12-23", "slot": "evening"},
        "model": "gemini-3.5-flash", "model_fallback": True})
    conv, _ = flow.start(NDR, AT, st, FakeTms(), TODAY)
    conv, _ = flow.handle(conv, "kal shaam bhej do", AT, st, FakeTms(), TODAY)

    page = api.get(f"/conversations/{conv['conversation_id']}").text
    assert "answered by the fallback model" in page
    assert "gemini-3.5-flash" in page


def test_a_model_failure_says_why_the_turn_was_unreadable(client, monkeypatch):
    """The page for the live conversation showed `intent unknown` with no reason,
    which reads as a customer nobody could understand. It was the model."""
    api, st = client
    monkeypatch.setattr(extract, "classify", lambda *a, **k: {
        "intent": "unknown", "slots": {},
        "model_error": {"status": 429, "detail": "HTTP 429",
                        "tried": ["gemini-3.5-flash-lite"]}})
    conv, _ = flow.start(NDR, AT, st, FakeTms(), TODAY)
    conv, _ = flow.handle(conv, "kal shaam bhej do", AT, st, FakeTms(), TODAY)

    turn = conv["turns"][-1]
    assert turn["model_error"]["status"] == 429
    assert turn["note"] == "the model did not answer (HTTP 429)"
    page = api.get(f"/conversations/{conv['conversation_id']}").text
    # Red, in the read column, not only as a grey note: this is an outage.
    assert 'class="bad">the model did not answer (HTTP 429)</span>' in page


# --- the dashboard's own check ------------------------------------------------

def probe_with(monkeypatch, handler):
    from app import main

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(
        transport=httpx.MockTransport(handler),
        base_url=kw.get("base_url", "https://x/v1"),
        headers=kw.get("headers"), timeout=kw.get("timeout", 5)))
    monkeypatch.setenv("LLM_API_KEY", "a-key")
    return main


def test_the_probe_asks_the_question_a_real_message_asks(monkeypatch):
    """A one-token ping passed all afternoon on 24 December while every real
    classification failed, so the row said "answered" through an outage."""
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {
            "content": '{"ok": true}'}}]})

    main = probe_with(monkeypatch, handler)
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    out = main._call_model()
    assert out["answered"] is True
    assert seen[0]["response_format"] == {"type": "json_object"}
    assert seen[0]["temperature"] == 0
    assert seen[0]["max_tokens"] > 1, "a one-token ping is not a real request"


def test_the_probe_reports_the_fallback_rather_than_the_primary(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.5-flash")

    def handler(request):
        if json.loads(request.content)["model"] == "gemini-3.5-flash-lite":
            return httpx.Response(429, json={"error": "quota"})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": '{"ok": true}'}}]})

    main = probe_with(monkeypatch, handler)
    out = main._call_model()
    assert out["answered"] is True
    assert out["name"] == "gemini-3.5-flash"
    assert "fallback" in out["detail"]


def test_the_probe_walks_the_same_chain_in_the_same_order(monkeypatch):
    """The row has to answer the question a message asks: would this be read
    now, by whichever model gets there first."""
    monkeypatch.delenv("LLM_FALLBACK_MODELS", raising=False)
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    asked = []

    def handler(request):
        asked.append(json.loads(request.content)["model"])
        return httpx.Response(429, json={"error": "quota"})

    main = probe_with(monkeypatch, handler)
    out = main._call_model()
    assert asked == extract.model_chain()
    assert asked == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                     "gemini-3.5-flash"]
    assert out["answered"] is False
    assert out["status"] == 429


# --- what the customer waits -------------------------------------------------

def test_the_primary_gets_twelve_seconds_and_a_fallback_six(monkeypatch):
    """Measured from the calls themselves: the budget each attempt is given."""
    monkeypatch.delenv("LLM_FALLBACK_MODELS", raising=False)
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("LLM_FALLBACK_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    budgets = []

    def handler(request):
        budgets.append(request.extensions.get("timeout"))
        return httpx.Response(429, json={"error": "quota"})

    extract.classify("kal shaam bhej do", TODAY, "hinglish",
                     client=client_with(handler))
    assert len(budgets) == 3
    read = [(b.get("read") if isinstance(b, dict) else getattr(b, "read", b))
            for b in budgets]
    assert [round(float(b), 1) for b in read] == [12.0, 6.0, 6.0]


def test_a_rate_limited_turn_costs_almost_nothing(monkeypatch):
    """The number the customer waits, measured rather than argued: one fast fail
    on the limited model, then the next model's answer."""
    import time as _time

    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.1-flash-lite")
    calls = []

    def handler(request):
        calls.append(json.loads(request.content)["model"])
        if calls[-1] == "gemini-3.5-flash-lite":
            return httpx.Response(429, json={"error": "quota"})
        return answer()

    started = _time.perf_counter()
    got = extract.classify("kal shaam bhej do", TODAY, "hinglish",
                           client=client_with(handler))
    elapsed = _time.perf_counter() - started
    print(f"\nrate-limited turn: {elapsed * 1000:.1f}ms, {len(calls)} calls")
    assert got["intent"] == "reattempt"
    assert len(calls) == 2
    assert elapsed < 0.5, f"a rate-limited turn took {elapsed:.2f}s"
