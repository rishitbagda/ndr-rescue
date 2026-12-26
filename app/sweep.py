"""The clock the service did not have.

M3 asks for one reminder when the customer does not reply, and then the desk.
Until now that existed only in the evaluation harness, which drives `remind()`
and `expire()` by hand: on the deployed service a conversation that went quiet
waited forever, and the desk queue never showed it either, because a stalled
conversation is not a hand-off, not an unknown write, and not a message after the
booking.

Two things make this honest on a single free instance that sleeps.

Due times are computed from timestamps, never from a tick count. A sweep that has
been asleep for three hours does the right thing once when it wakes, not six
times, and it cannot send a second reminder for a conversation it already
reminded: the `reminded` flag and the state machine are the guard.

The sweep never touches the delivery system. It sends a reminder and it hands a
conversation to a person. It has no TMS client to call, which is a stronger
promise than a rule about not calling one.
"""

import datetime as dt
import json
import os

from . import flow, state

# Fifteen minutes for the reminder, two hours for the desk. The client's ask is
# to reach every NDR customer within thirty minutes; a reminder at fifteen leaves
# room for the customer to answer inside that window. The hand-off at two hours
# is the client's own "median time to resolve under two hours": after that a
# person owns it, which is what the desk does today anyway.
DEFAULT_REMINDER_SECONDS = 900
DEFAULT_HANDOFF_SECONDS = 7200

# One page of the store is enough for a sweep on a pilot: the desk's list is
# bounded by the same number. A production sweep would page.
SWEEP_LIMIT = int(os.environ.get("SWEEP_LIMIT", "500"))

# The states a sweep has anything to say about.
WATCHED = (state.AWAITING_REPLY, state.CONFIRM, state.REMINDER_SENT)


def reminder_delay():
    return float(os.environ.get("REMINDER_DELAY_SECONDS", DEFAULT_REMINDER_SECONDS))


def handoff_delay():
    return float(os.environ.get("HANDOFF_DELAY_SECONDS", DEFAULT_HANDOFF_SECONDS))


def sweep_seconds():
    """How often the in-process sweep runs. 0 turns it off (tests use that)."""
    return float(os.environ.get("SWEEP_SECONDS", "60"))


def _moment(value):
    """An ISO timestamp with an offset, or None. Naive times are read as local:
    everything this app writes carries an offset, so a naive one is a mistake
    rather than a second convention."""
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.datetime.now().astimezone().tzinfo)
    return parsed


def last_touch(conv):
    """When the conversation last moved: the newest turn, or the row's own time.

    A turn is written for every message in either direction, including the
    reminder, so the newest turn is the clock this conversation runs on.
    """
    moments = [_moment(turn.get("at")) for turn in conv.get("turns") or []]
    moments = [moment for moment in moments if moment]
    if moments:
        return max(moments)
    return _moment(conv.get("updated_at"))


def due(conv, now):
    """What this conversation is owed now: "remind", "expire", or nothing.

    Pure, so the policy can be read and tested without a store.
    """
    if conv.get("state") not in WATCHED:
        return None
    touched = last_touch(conv)
    if touched is None:
        return None
    age = (now - touched).total_seconds()
    if conv["state"] in (state.AWAITING_REPLY, state.CONFIRM):
        if conv.get("reminded"):
            # Already reminded but not in REMINDER_SENT: the customer answered
            # and the conversation moved on. Nothing more is owed here.
            return None
        return "remind" if age >= reminder_delay() else None
    if conv["state"] == state.REMINDER_SENT:
        return "expire" if age >= handoff_delay() else None
    return None


def sweep(store, now=None, limit=None):
    """One pass: remind the quiet, hand the silent to the desk. Returns a summary.

    Idempotent by construction: `remind` and `expire` refuse a conversation that
    is not in the state they expect, so two sweeps in a row do one thing and then
    nothing. The summary is what a person watches, and what the cron endpoint
    answers with.
    """
    now = now or dt.datetime.now().astimezone()
    at = now.isoformat(timespec="seconds")
    summary = {"at": at, "checked": 0, "reminded": [], "expired": [], "failed": []}

    for row in store.recent(limit or SWEEP_LIMIT):
        try:
            conv = json.loads(row["payload"])
        except (KeyError, TypeError, ValueError):
            continue
        if conv.get("state") not in WATCHED:
            continue
        if conv.get("demo") or conv.get("play"):
            # A synthetic conversation has no customer to remind and no desk to
            # hand it to. Sweeping one is how the demo conversations were eaten:
            # the reminder at fifteen minutes and the hand-off at two hours turn
            # a demo into a no_reply nobody asked for.
            continue
        summary["checked"] += 1
        try:
            owed = due(conv, now)
            if owed == "remind":
                conv, messages = flow.remind(conv, at, store)
                if messages:
                    summary["reminded"].append(conv["conversation_id"])
            elif owed == "expire":
                conv, _ = flow.expire(conv, at, store)
                summary["expired"].append(conv["conversation_id"])
        except Exception as error:  # noqa: BLE001 - one conversation must not stop the pass
            summary["failed"].append({"id": row.get("conversation_id"),
                                      "error": str(error)})
    return summary
