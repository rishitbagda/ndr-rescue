# Architecture

One FastAPI service. It polls a delivery-management system (TMS) for failed
deliveries, runs one WhatsApp-style conversation per failure, and writes the
outcome back. Every page it serves is server-rendered HTML with no JavaScript.

The sentence the whole design follows: **the model reads; the code acts.**

## The shape of it

```
                       ┌──────────────────────────┐
   TMS sandbox         │  app/tms.py              │      ┌───────────────────┐
   GET /v1/ndr ───────►│  retries + backoff       │─────►│  app/flow.py      │
   POST /v1/shipments  │  30/min rate limit       │      │  one conversation │
        ▲              │  pagination (next_page)  │      │  per NDR          │
        │              │  Idempotency-Key header  │      └─────────┬─────────┘
        │              └──────────────────────────┘                │
        │ write-back                                               │
        │ (only from flow.write)                                   ▼
        │                                              ┌───────────────────────┐
        │                                              │ app/policy.py         │
        │                                              │ guards: STOP, abuse,  │
        │                                              │ money, dates, pincode │
        │                                              └───────────┬───────────┘
        │                                                          │
        │                                              ┌───────────▼───────────┐
        │                                              │ app/extract.py        │
        │                                              │ the only model call   │
        │                                              │ text → intent+slots   │
        │                                              └───────────┬───────────┘
        │                                                          │
        │              ┌──────────────────────────┐                │
        └──────────────┤  app/state.py            │◄───────────────┘
                       │  states, events, legal   │
                       │  moves; no IO            │
                       └────────────┬─────────────┘
                                    │
                       ┌────────────▼─────────────┐        ┌────────────────────┐
                       │  app/store.py (SQLite)   │        │  app/extras.py     │
                       │  app/pg.py (Postgres)    │───────►│  the pages:        │
                       │  conversations, writes,  │        │  /, /conversations │
                       │  suppressed              │        │  /dashboard, /eval │
                       └──────────────────────────┘        │  /writes, /queue   │
                                                           │  /insights, ...    │
   customer ──► POST /api/eval/conversations/{id}/messages │  read-only except  │
                (or the WhatsApp-style chat in front)      │  takeover          │
                                                           └────────────────────┘
```

Reading order for a person: `state.py`, then `policy.py`. Those two are the design;
everything else is plumbing around them.

## One turn, end to end

1. The NDR arrives (poll or webhook) and `flow.start` opens the conversation in
   the customer's language.
2. A customer message arrives. `policy` runs its guards **before** anything else:
   STOP, abuse, a money ask. A guard that fires ends the turn without the model
   ever seeing the text.
3. An address turn is parsed locally and never sent to a model.
4. `extract.classify` sends the message to the model with phone numbers and
   emails masked, and gets back an intent and a few slots.
5. `flow` validates the slots against the rules: a real date inside the window, no
   Sunday, a six-digit pincode that the TMS says it serves.
6. If something is missing it asks; if everything is there it reads the whole
   thing back and asks for a confirmation.
7. On confirmation, `flow.write` saves the idempotency key **before** calling the
   TMS, then calls it. Success closes the conversation. A lost response is
   recorded as unknown and the conversation goes to a person.

### How an NDR arrives

Three ways, and only one of them needs the evaluator. `POST /webhook` takes
`{"awb": ...}` and starts the conversation for it. `GET` or `POST /cron/poll`
polls the delivery system's open NDR feed and starts one conversation per row.
`POST /api/eval/conversations` is the evaluator's, for the one AWB it names. The
webhook and the poll are keyed on `DESK_KEY` and answer 404 without it, and both
use the instance's own `TMS_API_KEY` rather than a caller's, because the delivery
system does not know ours. Ingestion is off until `TMS_API_KEY` is set on the
host: until then both routes answer 503 with a sentence naming the variable,
rather than looking like a quiet day. Both are idempotent, so a webhook that
fires twice starts one conversation, and a poll skips an NDR whose conversation
is already in the store.

A poll starts at most `POLL_LIMIT` conversations, five by default. The sandbox
holds two thousand open NDRs, and a poll with no ceiling would start every one of
them on its first run: the store would fill, and every page would become a wall
of conversations nobody asked for. Five a run, every five minutes, is a trickle a
person can watch.

### The clock

`app/sweep.py` sends the one reminder and then hands the conversation to the
desk. Due times are computed from the newest turn's timestamp, never from a tick
count, so a pass that has been asleep does the work once when it wakes. It runs
from a loop inside the process every `SWEEP_SECONDS`, and `GET` or `POST
/cron/sweep` runs the same pass once for a scheduler outside the instance, which
is what bounds the lateness on a host that sleeps. The sweep has no TMS client at
all: it can remind and hand over, and it cannot write to the delivery system.

## Data model

Four tables, identical on SQLite and Postgres. `conversations` carries a JSON
payload because a conversation is one object that is read and written whole;
`writes`, `suppressed` and `conversation_keys` are relational because they are
queried on their own.

### `conversations`

| Column | Type | What it is |
| --- | --- | --- |
| `conversation_id` | TEXT, primary key | The NDR id, so a repeated event lands on the same row |
| `awb` | TEXT | The shipment |
| `state` | TEXT | Current state, indexed by nothing but read by every page |
| `outcome` | TEXT, nullable | The end state, once there is one |
| `payload` | TEXT | The whole conversation as JSON (below) |
| `updated_at` | TEXT | ISO 8601 with offset |

The payload holds everything the turn needs and every page renders:

```json
{
  "conversation_id": "NDR583F00004", "awb": "DLV583F100003",
  "reason_code": "CUSTOMER_NOT_REACHABLE", "language": "hi",
  "state": "AWAITING_REPLY", "outcome": null,
  "brand": "Sugar Cosmetics", "city": "Delhi", "phone": "91…",
  "payment_mode": "COD",
  "slots": {"date": "2026-12-25", "slot": "evening"},
  "asked": "ask_date", "clarified": false, "reminded": false,
  "awaiting_confirm": true, "intent": "reattempt",
  "turns": [{"at": "…", "customer": "…", "replies": ["…"],
             "intent": "reattempt", "slots": {}, "guard": null,
             "note": "", "from": "AWAITING_REPLY", "to": "AWAITING_REPLY"}],
  "timeline": [{"at": "…", "event": "write_attempted",
                "from": "WRITE_PENDING", "to": "WRITE_RECONCILED",
                "key": "8f0c…", "action": "reattempt"}],
  "last_messages": ["Ho gaya. Aapki delivery 25 December, shaam ke liye book hai."],
  "taken_over_by": null, "taken_over_at": null
}
```

`turns` is the audit view: what the customer said, what the machine read, which
guard fired, and what went back. `timeline` is every state change, including the
idempotency key of each write attempt. They are separate because a turn can move
the state more than once, and a state change can happen with no customer message
(a reminder, a takeover).

### `writes`

| Column | Type | What it is |
| --- | --- | --- |
| `key` | TEXT, primary key | **The idempotency key** |
| `awb` | TEXT | Which shipment |
| `action` | TEXT | `reattempt`, `address`, `payment-mode`, `rto`, `opt-out` |
| `payload` | TEXT | The exact body sent, canonical JSON |
| `status` | TEXT | `pending`, `done`, `failed`, `unknown` |
| `attempts` | INTEGER | How many times we called the TMS for this key |
| `response` | TEXT, nullable | What came back, or why nothing did |
| `created_at`, `updated_at` | TEXT | ISO 8601 with offset |

The key is **derived, not generated**:
`sha256("awb|action|canonical_payload")[:32]`. Same shipment, same action, same
body gives the same key forever, which is what makes a retry safe: the TMS
deduplicates on the header, and our own `reserve()` returns "already done" for a
key that finished. The row is inserted before the call, so a process that dies
mid-write leaves a `pending` row rather than no trace.

`status = unknown` is the important one. It means the call went out and we never
learned the result. It is never retried automatically: a retry on a write that
landed is a second delivery attempt the brand pays for. It goes to a person, with
the key intact.

### `suppressed`

| Column | Type | What it is |
| --- | --- | --- |
| `phone` | TEXT, primary key | The customer |
| `reason` | TEXT | Why we stopped |
| `created_at` | TEXT | When |

Checked in `flow.ineligible` before any conversation starts, so a STOP survives a
restart and applies to the next shipment too. This is the only list that can
silence a customer, so it is written only by the opt-out path, and a model-chosen
opt-out that the STOP guard does not corroborate goes to a person instead.

### `conversation_keys`

| Column | Type | What it is |
| --- | --- | --- |
| `conversation_id` | TEXT, primary key | The conversation the key belongs to |
| `api_key` | TEXT | The evaluator's sandbox tenant key for that conversation |
| `created_at` | TEXT | When it was stored |

The brief's body for a message turn is `{"text"}` only, so the key arrives once,
with the call that starts the conversation. It used to live in memory, and a
restart between two of a grader's calls answered 400 for every following turn
with no way for them to send it again. It is stored per conversation now and read
back when memory is empty. It is a sandbox tenant key: one tenant's shipments in
the sandbox, nothing else. It is never rendered on a page, never exported and
never logged.

## Trade-offs, and why

**The model reads; the code acts.** The model returns an intent and slots and
nothing else. It cannot choose a transition, write a reply or touch the TMS. That
costs flexibility: a case the state machine has no answer for goes to a person
even when the model understood it. It buys the guarantee that no model output can
book a Sunday, accept a truncated pincode or promise a refund, and it makes the
failure mode "a handoff" rather than "money spent".

**Deterministic guards over prompt instructions.** STOP, abuse and money are
functions that run before the model, not sentences in a prompt. A prompt can be
argued out of a rule; a function cannot. The cost is that the guards are only as
good as their vocabulary, which is exactly what the held-out set exposed: a
percent sign is not a word, so "15% off" sailed past the money guard until the
evaluation found it. The fix went into the guard, not into the prompt.

**An unknown write goes to a person, not to a retry.** Retrying is the natural
thing to do and it is wrong here: the TMS is flaky, writes succeed without their
responses arriving, and a second reschedule puts the same parcel in a courier's
run twice. The cost is a human minute per unknown write. The alternative is a
duplicate booking the brand pays for.

**One in-process lock per conversation.** It serialises two messages that arrive
together, and a takeover arriving mid-turn, without a database round trip. It is
in memory, so it does not exclude two instances; the idempotency key is what still
protects the TMS in that case, because it is derived from the request rather than
from the lock. At one free instance this is the right trade; at two it would move
into the database.

**SQLite locally, Postgres on the host.** `DATABASE_URL` selects `app/pg.py`;
unset, the store is a SQLite file. Both return the same row shapes, so nothing
above them knows which one it is talking to, and the suite stays offline and
instant. The Postgres paths are covered by `tests/test_pg.py`, which skips itself
unless `DATABASE_URL` is set: run it once before trusting a deploy.

**No JavaScript, no template engine.** Every page is a string built in
`app/extras.py`, escaped at the edge. It is unfashionable and it means a page
cannot be broken by a client-side error, a build step or a CDN, which matters when
the demo is a judge opening a URL. The cost is that anything interactive is a form
post and a redirect.

## What is not here

- **Payments.** Prepaid records consent and changes the mode; the TMS sends the
  link.
- **Per-brand configuration (G2).** Policy is code today, not data.
- **A billed cost per rescued shipment.** The figure on the dashboard is a model
  built from measured inputs: 235 model calls across the 300 conversations, the
  measured prompt and reply size, the published price of the model, divided by
  the share of conversations that are rescuable. Hosting is the whole width of
  the range, because nobody can know the monthly volume before a production run.
  What is not here is a bill: there is no production run to divide.
- **Voice, outbound calls, city redirects.** Deliberately out; see
  `docs/discovery.md`.
