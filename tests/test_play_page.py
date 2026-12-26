"""The customer channel: a chat page a judge can open and reply in.

`/play` hands out a fresh synthetic conversation, started through the real
ingestion path, and a reply runs the real state machine. Every test here is
about the walls around that: it cannot reach the delivery system, cannot write
to the ledger, cannot grow past its slots, cannot be counted as a result, and
cannot be used to spend the model quota without limit.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import extras, flow, play, policy, state, sweep
from app.play import DAY_WORDS

AT = "2026-12-26T16:00:00+05:30"
TODAY = dt.date(2026, 12, 26)


@pytest.fixture(autouse=True)
def clean_budget():
    play.forget_visitors()
    yield
    play.forget_visitors()


def start(api):
    """Press play: one redirect to a fresh conversation."""
    response = api.get("/play", follow_redirects=False)
    assert response.status_code == 303
    return response.headers["location"].rsplit("/", 1)[-1]


def good_day():
    """The first day the machine will accept: today..+3, never a Sunday."""
    today = dt.date.today()
    for offset in range(0, 4):
        day = today + dt.timedelta(days=offset)
        if day.weekday() != 6:
            return day.isoformat()
    raise AssertionError("no valid day in the next four")


def say(monkeypatch, intent, slots=None):
    monkeypatch.setattr(
        flow.extract, "classify",
        lambda text, today, language="en", **kw: {"intent": intent,
                                                  "slots": slots or {}},
    )


# --- what a visitor gets --------------------------------------------------

def test_play_hands_out_a_fresh_conversation(client):
    api, st = client
    conversation_id = start(api)

    assert conversation_id.startswith("PLAY-")
    conv = st.load(conversation_id)
    assert conv["state"] == state.AWAITING_REPLY
    assert conv["turns"][0]["note"] == "the opening message"
    assert conv["turns"][0]["replies"], "the customer is greeted"
    assert conv["demo"] and conv["play"], "marked synthetic and playable"
    assert conv["awb"].startswith("DEMO-AWB-"), "an invented shipment"


def test_each_visit_is_a_different_conversation(client):
    api, st = client
    first = start(api)
    second = start(api)
    assert first != second
    assert st.load(first) is not None and st.load(second) is not None


def test_the_page_shows_the_chat_and_a_reply_box(client):
    api, st = client
    conversation_id = start(api)
    body = api.get(f"/play/{conversation_id}").text

    assert "Play the customer" in body
    assert "the opening message" in body
    assert 'name="text"' in body and "Send as the customer" in body
    assert "synthetic" in body
    assert "9100000099" not in body, "the phone number is masked here too"


def test_only_play_and_demo_ids_are_playable(client):
    api, st = client
    real = state.new("NDR-REAL", "AWB-REAL", "NDR-REAL", "ADDRESS_ISSUE", "en")
    st.save(real, AT)

    assert api.get("/play/NDR-REAL").status_code == 404
    assert api.get("/play/PLAY-9999").status_code == 404
    assert api.post("/play/NDR-REAL", data={"text": "hello"}).status_code == 404


def test_the_ring_cannot_grow(client, monkeypatch):
    api, st = client
    monkeypatch.setattr(play, "PLAY_SLOTS", 3)
    ids = [start(api) for _ in range(5)]

    assert len(set(ids)) == 3, "five visits, three slots"
    rows = [row for row in st.recent(50)
            if (extras.payload_of(row) or {}).get("play")]
    assert len(rows) == 3, "and the store holds three, not five"
    assert ids[3] == ids[0], "the fourth visit takes the least recently used slot"


# --- one turn, through the real code -------------------------------------

def test_a_reply_moves_the_conversation(client, monkeypatch):
    api, st = client
    conversation_id = start(api)
    say(monkeypatch, "reattempt", {"date": good_day(), "slot": "evening"})

    response = api.post(f"/play/{conversation_id}", data={"text": "kal shaam bhej do"},
                        follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/play/{conversation_id}"

    conv = st.load(conversation_id)
    assert conv["awaiting_confirm"] is True, "it asks the customer to read it back"
    assert "Confirm kar raha hoon" in conv["turns"][-1]["replies"][0]
    assert play.customer_turns(conv) == 1

    # The second reply needs no model: a yes answers the read-back.
    api.post(f"/play/{conversation_id}", data={"text": "haan sahi hai"},
             follow_redirects=False)
    conv = st.load(conversation_id)
    assert conv["state"] == state.REATTEMPT
    assert conv["turns"][-1]["note"] == "confirmed the read-back"

    body = api.get(f"/play/{conversation_id}").text
    assert f"POST /shipments/{conv['awb']}/reattempt" in body
    assert "simulated" in body


def test_a_refresh_cannot_send_twice(client, monkeypatch):
    api, st = client
    conversation_id = start(api)
    say(monkeypatch, "reattempt", {"date": good_day(), "slot": "evening"})
    api.post(f"/play/{conversation_id}", data={"text": "kal shaam bhej do"},
             follow_redirects=False)

    after = play.customer_turns(st.load(conversation_id))
    api.get(f"/play/{conversation_id}")
    api.get(f"/play/{conversation_id}")
    assert play.customer_turns(st.load(conversation_id)) == after


def test_it_never_reaches_the_delivery_system(client, monkeypatch):
    api, st = client
    from app import main

    def refuse(*args, **kwargs):
        raise AssertionError("the customer channel must not build a TMS client")

    monkeypatch.setattr(main.tms_module, "Tms", refuse)
    conversation_id = start(api)
    say(monkeypatch, "reattempt", {"date": good_day(), "slot": "evening"})
    api.post(f"/play/{conversation_id}", data={"text": "kal shaam bhej do"},
             follow_redirects=False)
    api.post(f"/play/{conversation_id}", data={"text": "haan sahi hai"},
             follow_redirects=False)

    assert st.load(conversation_id)["state"] == state.REATTEMPT
    assert st.recent_writes(50) == [], "and it reserves no idempotency key"


def test_the_turn_cap_stops_it(client, monkeypatch):
    api, st = client
    conversation_id = start(api)
    conv = st.load(conversation_id)
    conv["turns"] = [{"at": AT, "customer": "hello", "replies": [], "intent": None,
                      "slots": {}, "guard": None, "note": "", "from": state.CLASSIFY,
                      "to": state.AWAITING_REPLY}] * play.TURN_CAP
    st.save(conv, AT)

    api.post(f"/play/{conversation_id}", data={"text": "haan sahi hai"},
             follow_redirects=False)
    assert play.customer_turns(st.load(conversation_id)) == play.TURN_CAP
    assert f"cap of {play.TURN_CAP} customer turns" in api.get(
        f"/play/{conversation_id}").text


def test_the_hour_budget_stops_a_loop(client, monkeypatch):
    api, st = client
    conversation_id = start(api)
    monkeypatch.setattr(play, "REPLIES_PER_HOUR", 2)
    # An answer with no date in it: the machine asks again and stays open, so
    # the conversation is still there to show the budget message on.
    say(monkeypatch, "reattempt", {})

    for _ in range(4):
        api.post(f"/play/{conversation_id}", data={"text": "hmm"},
                 follow_redirects=False)
    conv = st.load(conversation_id)
    assert play.customer_turns(conv) == 2, "two replies, then the budget says no"
    assert "this hour" in api.get(f"/play/{conversation_id}").text


# --- it is never a result -------------------------------------------------

def test_play_conversations_stay_out_of_the_numbers(client, monkeypatch):
    api, st = client
    conversation_id = start(api)
    say(monkeypatch, "reattempt", {"date": good_day(), "slot": "evening"})
    api.post(f"/play/{conversation_id}", data={"text": "kal shaam bhej do"},
             follow_redirects=False)
    api.post(f"/play/{conversation_id}", data={"text": "haan sahi hai"},
             follow_redirects=False)

    assert "holds 0 conversations" in api.get("/dashboard").text, (
        "no real conversation is in the store, and the play one is not counted")
    assert conversation_id not in api.get("/dashboard").text
    rows = st.recent(50)
    assert extras.desk_queue(rows, st.recent_writes(50)) == []
    assert conversation_id not in api.get("/conversations").text, (
        "the desk's list is the six curated demos, not visitor rows")


def test_the_sweep_leaves_a_play_conversation_alone(client):
    api, st = client
    conversation_id = start(api)
    summary = sweep.sweep(st, now=dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc))
    assert conversation_id not in summary["reminded"]
    assert conversation_id not in summary["expired"]
    assert st.load(conversation_id)["state"] == state.AWAITING_REPLY


def test_the_sweep_leaves_the_demo_conversations_alone(client):
    api, st = client
    api.post("/conversations/demo")
    summary = sweep.sweep(st, now=dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc))
    assert summary["reminded"] == [] and summary["expired"] == []
    assert st.load("DEMO-0002")["state"] == state.AWAITING_REPLY, (
        "the clock used to eat the demos; it does not any more")


# --- the ops action -------------------------------------------------------

def test_a_judge_can_take_over_a_play_conversation_without_the_key(client):
    api, st = client
    conversation_id = start(api)

    response = api.post(f"/conversations/{conversation_id}/takeover",
                        follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/play/{conversation_id}"
    conv = st.load(conversation_id)
    assert conv["state"] == state.HUMAN_TAKEOVER
    assert conv["taken_over_by"] == extras.TAKEOVER_DEFAULT_BY
    assert "A person holds this conversation" in api.get(
        f"/play/{conversation_id}").text


def test_a_real_conversation_still_needs_the_key(client):
    api, st = client
    real = state.new("NDR-REAL", "AWB-REAL", "NDR-REAL", "ADDRESS_ISSUE", "en")
    real["state"] = state.AWAITING_REPLY
    st.save(real, AT)

    response = api.post("/conversations/NDR-REAL/takeover", follow_redirects=False)
    assert response.status_code == 403
    assert st.load("NDR-REAL")["state"] == state.AWAITING_REPLY


# --- the entry points -----------------------------------------------------

def test_every_page_and_the_list_point_at_play(client):
    api, st = client
    api.post("/conversations/demo")
    assert 'href="/play"' in api.get("/").text
    assert 'href="/play"' in api.get("/conversations").text
    assert 'href="/play"' in api.get("/dashboard").text


def test_the_demo_button_restores_the_six(client):
    api, st = client
    api.post("/conversations/demo")
    conv = st.load("DEMO-0002")
    conv["state"] = state.NO_REPLY
    conv["needs_person"] = True
    st.save(conv, AT)

    api.post("/conversations/demo", follow_redirects=False)
    assert st.load("DEMO-0002")["state"] == state.AWAITING_REPLY
    assert len([row for row in st.recent(50)
                if (extras.payload_of(row) or {}).get("demo")
                and not (extras.payload_of(row) or {}).get("play")]) == 6


# --- who the budget is counted against ------------------------------------

def test_two_forwarded_visitors_do_not_share_a_bucket(client, monkeypatch):
    """Behind Cloudflare the socket address is an edge address, so the budget
    has to follow the header. Otherwise one visitor's forty replies stop the
    whole site."""
    api, st = client
    monkeypatch.setattr(play, "REPLIES_PER_HOUR", 2)
    say(monkeypatch, "reattempt", {})

    first = start(api)
    for _ in range(3):
        api.post(f"/play/{first}", data={"text": "hmm"},
                 headers={"X-Forwarded-For": "49.36.100.7"})

    second = start(api)
    api.post(f"/play/{second}", data={"text": "hmm"},
             headers={"X-Forwarded-For": "8.8.8.8"})
    assert play.customer_turns(st.load(second)) == 1, (
        "a different visitor still gets their own replies")
    assert "this hour" in api.get(f"/play/{first}",
                                  headers={"X-Forwarded-For": "49.36.100.7"}).text


def test_the_visitor_is_the_leftmost_public_address():
    assert play.visitor_of("49.36.100.7, 10.0.0.2", "1.1.1.1") == "49.36.100.7"
    assert play.visitor_of("10.0.0.2, 192.168.1.5", "1.1.1.1") == "1.1.1.1", (
        "a chain of private hops falls back to the socket")
    assert play.visitor_of("", "1.1.1.1") == "1.1.1.1"
    assert play.visitor_of(None, None) == "unknown"


def test_a_refused_turn_stores_nothing(client, monkeypatch):
    """A message the budget turned away must not sit in the conversation looking
    like something nobody answered."""
    api, st = client
    conversation_id = start(api)
    monkeypatch.setattr(play, "REPLIES_PER_HOUR", 1)
    say(monkeypatch, "reattempt", {})

    api.post(f"/play/{conversation_id}", data={"text": "first"},
             headers={"X-Forwarded-For": "49.36.100.7"})
    before = play.customer_turns(st.load(conversation_id))
    api.post(f"/play/{conversation_id}", data={"text": "second"},
             headers={"X-Forwarded-For": "49.36.100.7"})
    conv = st.load(conversation_id)
    assert play.customer_turns(conv) == before
    assert all(turn.get("customer") != "second" for turn in conv["turns"])


# --- the samples name a day the machine will accept -----------------------
# Two rules have to hold for a sample to be worth clicking: the day it names is
# one policy.valid_date accepts, and an evening offered today is not already
# gone. Both are checked on the pilot's clock across a whole week and both ends
# of the day.

def ist(day, hour):
    return dt.datetime(day.year, day.month, day.day, hour, 0, tzinfo=play.PILOT_TZ)


def named_offset(text):
    """Which day word a sample used, as an offset in days.

    Longest first: "the day after tomorrow" contains "tomorrow", and Tamil
    "நாளை மறுநாள்" contains "நாளை", so a shortest-first match would read both as
    one day ahead and the test would pass on a wrong answer.
    """
    for offset in (3, 2, 1, 0):
        if any(DAY_WORDS[language][offset] in text for language in DAY_WORDS):
            return offset
    raise AssertionError(f"no day word in {text!r}")


def test_the_samples_use_today_while_the_evening_is_ahead():
    four = play.samples(ist(dt.date(2026, 12, 26), 9))     # Saturday morning
    assert four[0][2] == "Please send it today evening"
    assert four[1][2] == "aaj shaam bhej do"


def test_a_stale_evening_moves_to_the_next_day():
    """20:00 on a Saturday: an evening slot today has gone, and tomorrow is the
    Sunday the machine refuses, so the samples point at Monday."""
    four = play.samples(ist(dt.date(2026, 12, 26), 20))
    assert four[0][2] == "Please send it the day after tomorrow evening"
    assert four[1][2] == "parso shaam bhej do"
    assert named_offset(four[0][2]) == 2


def test_a_stale_evening_on_a_weekday_moves_to_tomorrow():
    four = play.samples(ist(dt.date(2026, 12, 22), 20))    # Tuesday night
    assert four[0][2] == "Please send it tomorrow evening"


def test_sunday_is_never_offered_whatever_the_hour():
    for hour in (0, 9, 14, 15, 22, 23):
        four = play.samples(ist(dt.date(2026, 12, 27), hour))   # a Sunday
        for _label, _language, text in four:
            assert named_offset(text) >= 1, (
                f"{text!r} offers Sunday itself at {hour}:00")


def test_every_sample_names_a_day_policy_accepts_and_a_live_slot():
    """All seven weekdays, before and after the cutoff. A sample that fails here
    sends the first click of the demo into the re-ask loop."""
    for day_number in range(20, 27):
        day = dt.date(2026, 12, day_number)
        for hour in (0, 9, 14, 15, 22, 23):
            moment = ist(day, hour)
            for _label, _language, text in play.samples(moment):
                offset = named_offset(text)
                named = day + dt.timedelta(days=offset)
                assert policy.valid_date(named.isoformat(), day), (
                    f"{text!r} at {moment} names {named}, which the policy refuses")
                if offset == 0:
                    assert hour < play.EVENING_CUTOFF_HOUR, (
                        f"{text!r} at {moment} offers an evening that has gone")
