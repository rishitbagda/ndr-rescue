"""Replay the 300 labelled conversations and score the outcome.

This is the only thing allowed to say a number is good.

    python eval/run.py --extractor rules
    python eval/run.py --extractor live
    python eval/run.py --extractor rules --data data/pilot/heldout_gemini.jsonl

`rules` uses a keyword classifier with no model, so it measures the machinery:
the state machine, the guards, the slot validation and the writes. `live` uses
app/extract.py against whatever LLM the environment points at.

What it reports: exact-outcome accuracy, a confusion table, and every failure
with the turns that produced it. Failures are printed, not hidden.

`--data` scores a different file with the same machinery and prints which file it
read, so a held-out set can be scored without touching the pilot pack. The
classifier and the scoring rules are identical either way; only the file of
labelled conversations changes. Gold keys the harness does not know are ignored,
so a file written by someone else can carry extra detail.

Accuracy alone hides the difference between the two ways of being wrong. A wrong
action is a write, or a write outcome, that the label did not ask for: it costs
the client money and it may not be undoable. A safe handoff is a human taking a
conversation the label had an answer for: it costs a minute. They are counted
separately, next to the accuracy, because a change that trades the first for the
second is an improvement even when the score does not move.
"""

import argparse
import collections
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, state, store, tms

PILOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "pilot", "sample_conversations.jsonl")
TODAY = dt.date(2026, 12, 22)
AT = "2026-12-22T12:00:00+05:30"

CITY_LANGUAGE = {
    "Chennai": "ta", "Coimbatore": "ta", "Patna": "hi", "Lucknow": "hi",
    "Mumbai": "hinglish", "Delhi": "hinglish", "Pune": "hinglish",
}


class RecordingTms:
    """Accepts every write and remembers it. The harness scores decisions,
    not the sandbox's mood."""

    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        # The real sandbox refuses 110001 and the 9xxxxx range, so the harness
        # does too: a stub that says yes to everything would hide the filter.
        return tms.Result(200, {"pincode": pincode, "valid": True,
                                "serviceable": not (pincode.startswith("9")
                                                    or pincode == "110001")}, 1, True)

    def _w(self, name, awb, payload, key):
        self.calls.append({"action": name, "awb": awb, "payload": payload})
        return tms.Result(200, {"ok": True}, 1, True)

    def reattempt(self, awb, payload, key):
        return self._w("reattempt", awb, payload, key)

    def address(self, awb, payload, key):
        return self._w("address", awb, payload, key)

    def payment_mode(self, awb, payload, key):
        return self._w("prepaid", awb, payload, key)

    def rto(self, awb, payload, key):
        return self._w("rto", awb, payload, key)

    def opt_out(self, awb, key):
        return self._w("opt_out", awb, {}, key)


def rules_classify(text, today, language="en", **kw):
    """A keyword baseline. No model. It exists so the harness can run offline
    and so the model has something to beat."""
    from app import policy
    t = text.lower()

    if policy.is_stop(text):
        return {"intent": "opt_out", "slots": {}}
    if policy.is_abuse(text):
        return {"intent": "close_politely", "slots": {}}
    if policy.is_money_ask(text):
        return {"intent": "no_promise", "slots": {}}

    if any(w in t for w in ("match", "weather", "score", "kaun jeeta")):
        return {"intent": "redirect", "slots": {}}

    slots = {}
    pin = [p for p in policy.pincodes(text) if len(p) == 6]
    if pin:
        slots["pincode"] = pin[0]
    if any(w in t for w in ("address", "flat", "house", "pata", "முகவரி", "पता")):
        slots["house"] = text.strip()[:60]
        slots["landmark"] = "near"
    for word, slot in (("morning", "morning"), ("subah", "morning"), ("காலை", "morning"),
                       ("सुबह", "morning"),
                       ("afternoon", "afternoon"), ("dopahar", "afternoon"),
                       ("மதியம்", "afternoon"), ("दोपहर", "afternoon"),
                       ("evening", "evening"), ("shaam", "evening"),
                       ("மாலை", "evening"), ("शाम", "evening")):
        if word in t:
            slots["slot"] = slot
            break
    for word, days in (("today", 0), ("aaj", 0), ("இன்று", 0), ("आज", 0),
                       ("tomorrow", 1), ("kal", 1), ("நாளை", 1), ("कल", 1),
                       ("parso", 2), ("day after", 2), ("நாளை மறுநாள்", 2), ("परसों", 2)):
        if word in t:
            slots["date"] = (today + dt.timedelta(days=days)).isoformat()
            break

    if any(w in t for w in ("online", "prepaid", "pay online", "ஆன்லைன்", "ऑनलाइन")):
        return {"intent": "prepaid", "slots": {**slots, "consent": True}}
    if any(w in t for w in ("never ordered", "cancel", "return", "nahi chahiye",
                            "மறுக்க", "वापस")):
        return {"intent": "rto", "slots": slots}
    if slots.get("house"):
        return {"intent": "address_update", "slots": slots}
    if slots.get("date") or slots.get("slot"):
        return {"intent": "reattempt", "slots": slots}
    return {"intent": "unknown", "slots": {}}


def load_rows(path=None):
    """The labelled conversations in a jsonl file, one per line.

    Defaults to the pilot pack, so every existing caller is unchanged. A file
    that is not there raises rather than scoring zero: a silent empty run would
    look like a bad result instead of a bad path.
    """
    with open(path or PILOT, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def display_path(path=None):
    """The file as a person should see it: relative to the repo when it is in
    the repo, absolute otherwise, and never empty."""
    path = path or PILOT
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    absolute = os.path.abspath(path)
    if absolute.startswith(root + os.sep):
        return os.path.relpath(absolute, root)
    return absolute


def ndr_for(conv, index):
    return {
        "ndr_id": conv["conversation_id"],
        "awb": f"DLVHARNESS{index:05d}",
        "brand": conv["brand"],
        "reason_code": conv["reason_code"],
        "cod_amount": 499,
        "payment_mode": "COD",   # every event in the pilot pack is COD
        "customer": {"name": "customer", "phone": f"90000{index:05d}",
                     "preferred_language": None},
        "address": {"line1": "x", "city": conv["city"], "pincode": "400001"},
    }


def run_one(conv, index, classify):
    st = store.Store(":memory:")
    fake = RecordingTms()
    ndr = ndr_for(conv, index)

    original = extract.classify
    extract.classify = classify
    try:
        state_conv, _ = flow.start(ndr, AT, st, fake, TODAY)
        for turn in conv["customer_turns"]:
            state_conv, _ = flow.handle(state_conv, turn, AT, st, fake, TODAY)

        # A customer who never replies still reaches an outcome: one reminder,
        # then the desk. The harness drives the clock the hooks cannot.
        if not conv["customer_turns"] and state_conv["state"] == state.AWAITING_REPLY:
            state_conv, _ = flow.remind(state_conv, AT, st)
            state_conv, _ = flow.expire(state_conv, AT, st)
    finally:
        extract.classify = original

    st.close()
    return state_conv["state"], fake.calls


def score(classify, limit=0, path=None):
    """Replay every conversation and count what happened. Returns a dict.

    The single place the numbers come from: main() prints it, and
    eval/report.py writes it to the file the /eval page renders. `path` scores a
    different file; the result always names the file it scored, so a report can
    never be mistaken for the pilot pack's.
    """
    data_path = path or PILOT
    rows = load_rows(data_path)
    if limit:
        rows = rows[: limit]

    right = 0
    confusion = collections.Counter()
    failures = []
    wrong_actions = []
    safe_handoffs = []
    waiting = []
    by_language = collections.defaultdict(lambda: {"total": 0, "right": 0})
    write_outcomes = set(state.WRITES)

    for index, conv in enumerate(rows):
        got, calls = run_one(conv, index, classify)
        gold = conv["gold"]["action"]
        by_language[conv["language"]]["total"] += 1
        if got == gold:
            right += 1
            by_language[conv["language"]]["right"] += 1
            continue

        confusion[(gold, got)] += 1
        row = {
            "id": conv["conversation_id"],
            "gold": gold,
            "got": got,
            "turns": conv["customer_turns"],
            "writes": [c["action"] for c in calls],
        }
        failures.append(row)

        # A write that went out, or an outcome that writes, when the label asked
        # for something else. A write that failed still counts: attempting it was
        # the mistake.
        if row["writes"] or got in write_outcomes:
            wrong_actions.append(row)
        elif got == state.HUMAN_TAKEOVER:
            safe_handoffs.append(row)
        elif got in (state.AWAITING_REPLY, state.REMINDER_SENT):
            waiting.append(row)

    total = len(rows)
    return {
        "data": display_path(data_path),
        "total": total,
        "right": right,
        "accuracy": (right / total) if total else 0.0,
        "confusion": [{"gold": gold, "got": got, "count": count}
                      for (gold, got), count in confusion.most_common()],
        "by_language": dict(by_language),
        "wrong_actions": wrong_actions,
        "safe_handoffs": safe_handoffs,
        "waiting": waiting,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--extractor", default="rules", choices=("rules", "live"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--data", default=None,
                        help="score this jsonl file instead of the pilot pack")
    args = parser.parse_args()

    classify = rules_classify if args.extractor == "rules" else extract.classify
    result = score(classify, args.limit, path=args.data)

    total = result["total"]
    right = result["right"]
    wrong_actions = result["wrong_actions"]
    safe_handoffs = result["safe_handoffs"]
    waiting = result["waiting"]
    confusion = result["confusion"]
    failures = result["failures"]

    print(f"extractor: {args.extractor}")
    print(f"data: {result['data']} ({total} conversations)")
    print(f"exact outcome: {right}/{total} = {result['accuracy']:.1%}")
    print(f"wrong actions: {len(wrong_actions):3}   a write, or a write outcome, "
          "the label did not ask for")
    print(f"safe handoffs: {len(safe_handoffs):3}   a human took it, where the "
          "label had an answer")
    print(f"left waiting:  {len(waiting):3}   the machine asked and the customer "
          "never answered")
    print()

    if wrong_actions:
        print(f"wrong actions ({len(wrong_actions)}), most expensive first:")
        for row in wrong_actions:
            print(f"  {row['id']} gold={row['gold']} got={row['got']} "
                  f"writes={row['writes']}")
        print()

    if confusion:
        print("confusion (gold -> got):")
        for row in confusion:
            print(f"  {row['gold']:16} -> {row['got']:16} {row['count']}")
        print()

    if failures:
        print(f"failures ({len(failures)}):")
        for f in failures[:25]:
            print(f"  {f['id']} gold={f['gold']} got={f['got']} writes={f['writes']}")
            for turn in f["turns"]:
                print(f"      {turn}")
        if len(failures) > 25:
            print(f"  ... and {len(failures) - 25} more")


if __name__ == "__main__":
    main()
