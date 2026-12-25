"""The clock: one reminder, then the desk, and nothing else.

M3 says the customer gets one reminder and then the desk gets the conversation.
That only existed in the harness until now, so these tests are about the deployed
behaviour: the sweep runs on due times rather than ticks, it cannot send a second
reminder, it survives a restart, it puts the conversation where the desk can see
it, and it never writes to the delivery system.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, sweep, tms

AT = dt.datetime(2026, 12, 25, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
TODAY = dt.date(2026, 12, 25)


class RecordingTms:
    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"valid": True, "serviceable": True}, 1, True)

    def _write(self, name):
        self.calls.append(name)
        return tms.Result(200, {"ok": True}, 1, True)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt")

    def address(self, awb, payload, key):
        return self._write("address")

    def payment_mode(self, awb, payload, key):
        return self._write("payment_mode")

    def rto(self, awb, payload, key):
        return self._write("rto")

    def opt_out(self, awb, key):
        return self._write("opt_out")


def make_store(tmp_path=None):
    from app import store as store_module
    return store_module.Store(str(tmp_path / "sweep.db") if tmp_path else ":memory:")


def opened(store, cid="NDR-SWEEP", at=AT.isoformat(timespec="seconds")):
    """A conversation that has asked its question and is waiting."""
    conv = state.new(cid, "AWB-SWEEP", cid, "CUSTOMER_NOT_REACHABLE", "hinglish",
                     phone="917003731779", payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    conv["turns"] = [{"at": at, "customer": None, "replies": ["Delivery kal?"],
                      "intent": None, "slots": {}, "guard": None, "note": "opening",
                      "from": state.OPENING_SENT, "to": state.AWAITING_REPLY}]
    store.save(conv, at)
    return conv


def test_nothing_is_owed_before_the_reminder_delay(tmp_path):
    store = make_store(tmp_path)
    opened(store)
    summary = sweep.sweep(store, now=AT + dt.timedelta(minutes=5))
    assert summary["reminded"] == []
    assert store.load("NDR-SWEEP")["state"] == state.AWAITING_REPLY


def test_the_reminder_goes_out_once_the_delay_has_passed(tmp_path):
    store = make_store(tmp_path)
    opened(store)
    summary = sweep.sweep(store, now=AT + dt.timedelta(minutes=16))

    assert summary["reminded"] == ["NDR-SWEEP"]
    conv = store.load("NDR-SWEEP")
    assert conv["state"] == state.REMINDER_SENT
    assert conv["reminded"] is True
    assert conv["turns"][-1]["replies"], "the reminder was actually sent"


def test_a_second_sweep_sends_nothing(tmp_path):
    store = make_store(tmp_path)
    opened(store)
    sweep.sweep(store, now=AT + dt.timedelta(minutes=16))
    summary = sweep.sweep(store, now=AT + dt.timedelta(minutes=17))
    assert summary["reminded"] == []
    assert summary["expired"] == []


def test_a_sweep_that_slept_for_hours_does_the_right_thing_once(tmp_path):
    """A free instance stops when nobody is asking. Waking up must not send the
    reminder three times because three intervals passed."""
    store = make_store(tmp_path)
    opened(store)
    summary = sweep.sweep(store, now=AT + dt.timedelta(hours=3))
    assert summary["reminded"] == ["NDR-SWEEP"]

    conv = store.load("NDR-SWEEP")
    reminders = [turn for turn in conv["turns"] if turn.get("note") == "the reminder, sent once"]
    assert len(reminders) == 1

    # The next pass owes the hand-off, measured from the reminder rather than
    # from the opening, so it is not immediately due.
    summary = sweep.sweep(store, now=AT + dt.timedelta(hours=3, minutes=1))
    assert summary["expired"] == []
    summary = sweep.sweep(store, now=AT + dt.timedelta(hours=5, minutes=1))
    assert summary["expired"] == ["NDR-SWEEP"]


def test_the_reminder_survives_a_restart(tmp_path):
    store = make_store(tmp_path)
    opened(store)
    sweep.sweep(store, now=AT + dt.timedelta(minutes=16))
    store.close()

    reopened = make_store(tmp_path)
    summary = sweep.sweep(reopened, now=AT + dt.timedelta(minutes=20))
    assert summary["reminded"] == [], "a new process does not remind again"
    reopened.close()


def test_the_hand_off_puts_the_conversation_in_front_of_a_person(tmp_path):
    from app import extras

    store = make_store(tmp_path)
    opened(store)
    sweep.sweep(store, now=AT + dt.timedelta(minutes=16))
    summary = sweep.sweep(store, now=AT + dt.timedelta(hours=3))

    assert summary["expired"] == ["NDR-SWEEP"]
    conv = store.load("NDR-SWEEP")
    assert conv["state"] == state.NO_REPLY
    assert conv.get("needs_person") is True

    queue = extras.desk_queue(store.recent(50), store.recent_writes(50))
    assert [item["id"] for item in queue] == ["NDR-SWEEP"], "silence is visible now"


def test_silence_never_writes_to_the_delivery_system(tmp_path):
    """The sweep has no TMS client at all, so this is a structural promise
    rather than a rule it remembers to follow."""
    store = make_store(tmp_path)
    opened(store)
    sweep.sweep(store, now=AT + dt.timedelta(minutes=16))
    sweep.sweep(store, now=AT + dt.timedelta(hours=3))

    assert store.recent_writes(50) == []
    assert store.load("NDR-SWEEP")["outcome"] == state.NO_REPLY


def test_a_conversation_with_a_person_on_it_is_left_alone(tmp_path):
    store = make_store(tmp_path)
    conv = opened(store)
    conv["state"] = state.HUMAN_TAKEOVER
    store.save(conv, AT.isoformat(timespec="seconds"))

    summary = sweep.sweep(store, now=AT + dt.timedelta(days=1))
    assert summary["checked"] == 0
    assert store.load("NDR-SWEEP")["state"] == state.HUMAN_TAKEOVER


def test_a_finished_conversation_is_left_alone(tmp_path):
    store = make_store(tmp_path)
    conv = opened(store)
    conv["state"] = state.REATTEMPT
    conv["outcome"] = state.REATTEMPT
    store.save(conv, AT.isoformat(timespec="seconds"))

    summary = sweep.sweep(store, now=AT + dt.timedelta(days=1))
    assert summary["checked"] == 0


def test_the_delays_are_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("REMINDER_DELAY_SECONDS", "60")
    monkeypatch.setenv("HANDOFF_DELAY_SECONDS", "120")
    store = make_store(tmp_path)
    opened(store)

    assert sweep.sweep(store, now=AT + dt.timedelta(seconds=61))["reminded"] == ["NDR-SWEEP"]
    assert sweep.sweep(store, now=AT + dt.timedelta(seconds=61 + 121))["expired"] == ["NDR-SWEEP"]


def test_the_cron_endpoint_needs_the_desk_key(client, monkeypatch):
    from app import state as state_module
    test_client, store = client
    monkeypatch.setenv("DESK_KEY", "desk-key-for-the-test")
    opened(store)

    assert test_client.post("/cron/sweep").status_code == 404
    assert test_client.post("/cron/sweep", params={"key": "wrong"}).status_code == 404

    # Move the conversation into the past so the sweep owes it a reminder.
    conv = store.load("NDR-SWEEP")
    conv["turns"][0]["at"] = (dt.datetime.now().astimezone()
                              - dt.timedelta(hours=1)).isoformat(timespec="seconds")
    store.save(conv, conv["turns"][0]["at"])

    response = test_client.post("/cron/sweep", params={"key": "desk-key-for-the-test"})
    assert response.status_code == 200
    body = response.json()
    assert body["reminded"] == ["NDR-SWEEP"]
    assert body["checked"] == 1
    assert store.load("NDR-SWEEP")["state"] == state_module.REMINDER_SENT

    again = test_client.post("/cron/sweep", params={"key": "desk-key-for-the-test"}).json()
    assert again["reminded"] == [], "idempotent: it runs every five minutes"


def test_a_reminder_without_a_brand_does_not_say_your_in_hindi():
    """The placeholder fallback used to be the English word "your", which read
    "Aapke your order ke baare mein" to a Hinglish customer."""
    from app import reply

    for language in reply.LANGUAGES:
        text = reply.render("reminder_nobrand", language)
        assert "{" not in text and "}" not in text
        assert "  " not in text
    assert "your" not in reply.render("reminder_nobrand", "hinglish")
    assert "your" not in reply.render("reminder_nobrand", "hi")
    assert "your" not in reply.render("reminder_nobrand", "ta")
