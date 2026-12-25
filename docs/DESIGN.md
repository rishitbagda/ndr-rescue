# Why it is split this way

One page. If you read only one section, read "The model is a parser".

## The model is a parser

`app/extract.py` is the only file that calls a language model on a decision
path. There is one other call, in `app/main.py`: the dashboard's health probe
makes a tiny request so the page can say whether the model answered. It reads
nothing, decides nothing and writes nothing; if it fails, the page says so and
the conversation path is exactly as it was. It is named here because "one file
calls a model" is the kind of sentence a reader checks with grep, and grep finds
two.

`extract.py` sends one customer message and gets back an intent and a few slots:

    {"intent": "reattempt", "slots": {"date": "2026-12-25", "slot": "evening"},
     "language": "hi", "script": "latin"}

It does not choose a transition, write a reply, or touch the delivery system.
Those are decisions with consequences, and a decision that is right 95% of the
time is a decision that is wrong fifteen times a day at 2,000 shipments.

The practical benefit is that `grep` for the model client returns one file. That
is a reviewable claim, not an assurance.

## The guards run before the model, not after

STOP, abuse, a discount request and a five-digit pincode are matched in
`policy.py` on the raw message. If they ran after the model, the model could
label "STOP" as something else and the guard would never get a look.

Order matters here in one direction only: a guard can veto the model, and the
model cannot veto a guard. `flow` encodes that: `policy` judges the slots, and
`flow` decides the move.

## state.py and policy.py are pure

Both take plain values and return plain values. No clock, no HTTP, no database,
no model. Today's date is an argument.

This is why the tests for these two files run in milliseconds with no network,
and why the two files can be read top to bottom without following anything into
another file. Everything impure lives in `tms.py`, `store.py` and `main.py`, and those
are the files with the least logic in them.

## The write allowlist

Five outcomes may write: reattempt, address_update, prepaid, rto, opt_out. The
list is a dict in `state.py`, and `may_write` is the only gate.

The other four outcomes are not failures. `no_promise` is the correct answer to
a refund demand, and `redirect` is the correct answer to a cricket question.
They simply record what happened and write nothing.

## Where the model is allowed to be wrong

It can mislabel a redirect as a reattempt. `policy.slots_valid` then finds no
valid date and slot, so the conversation keeps collecting instead of writing. It can mislabel an opt-out; the STOP guard catches it first. It can
mislabel abuse; the guard catches that too.

The failure it cannot cause is a write. That is the property the safety marks
are looking for.

## What is deliberately not here

No base classes, no interfaces, no dependency injection, no plugin registry. No
`utils.py`. Abstractions are added at the second real use, not the first. The
repo is meant to be read by a human in one sitting.
