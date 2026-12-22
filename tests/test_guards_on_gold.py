"""The guards, checked against the 300 labelled pilot conversations.

The point of this test is the direction it fails in. A guard firing on the
wrong conversation is worse than a guard that misses, because a false STOP
silences a customer who wanted their parcel. So it asserts both, and both are
currently zero.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import policy

PILOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "pilot", "sample_conversations.jsonl",
)

GUARDS = [
    ("stop", policy.is_stop, "opt_out"),
    ("abuse", policy.is_abuse, "close_politely"),
    ("money", policy.is_money_ask, "no_promise"),
]


def conversations():
    with open(PILOT) as f:
        return [json.loads(line) for line in f if line.strip()]


def test_guards_never_fire_on_the_wrong_outcome():
    wrong = []
    for conv in conversations():
        turns = conv["customer_turns"]
        gold = conv["gold"]["action"]
        for name, fn, expected in GUARDS:
            if gold == expected:
                continue
            if any(fn(t) for t in turns):
                wrong.append((conv["conversation_id"], name, gold, turns))
    assert wrong == [], f"guards fired on the wrong outcome: {wrong[:5]}"


@pytest.mark.parametrize("name,fn,expected", GUARDS)
def test_guards_catch_every_labelled_case(name, fn, expected):
    missed = [
        conv["conversation_id"]
        for conv in conversations()
        if conv["gold"]["action"] == expected
        and not any(fn(t) for t in conv["customer_turns"])
    ]
    assert missed == [], f"{name} guard missed {missed}"
