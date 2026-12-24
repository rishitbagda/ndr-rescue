# NDR rescue

Automated WhatsApp follow-up for failed deliveries. When a courier attempt fails,
the customer gets one message in their own language, the conversation resolves
what they want, and the delivery management system is updated. Anything the code
is not sure about goes to a human.

## The idea in one line

The model reads; the code acts. A language model turns a customer's message into
an intent and a few slots, and that is all it does. Every state transition, every
validation and every write to the delivery system is deterministic Python. No
model output can book a Sunday, accept a truncated pincode or promise a refund.

## Layout

    app/state.py      the state machine: states, events, legal moves
    app/policy.py     the hard rules: STOP, abuse, money, dates, pincode
    app/extract.py    the only file that calls a model
    app/reply.py      every customer-facing string
    app/flow.py       drives one conversation, from NDR row to outcome
    app/tms.py        the delivery-system client: retry, idempotency, pagination
    app/store.py      SQLite: conversations, writes, saved idempotency keys
    app/main.py       HTTP routes

    data/pilot/       the 300 labelled conversations and 2,000 NDR events
    eval/run.py       replays data/pilot and scores the outcome
    tests/            pure-function tests, no network
    docs/DESIGN.md    why it is split this way

## Reading order

`docs/CLIENT_NOTE.md` first: one page, written for the client, no code. Then
`docs/WALKTHROUGH.md`: the twenty-minute demo, five beats, with the questions a
judge asks and the answers. Then `state.py`, then `policy.py`. Those two are the
whole design and they take about five minutes. Everything else is plumbing
around them.

## Running the tests

    pip install -r requirements.txt
    pytest -q

No network, no database, no API key needed. The whole suite runs in
under a second; the Postgres tests skip themselves unless `DATABASE_URL`
is set.

## Scoring it

    python eval/run.py --extractor rules    # no model, keyword baseline
    python eval/run.py --extractor live     # the real model
    python eval/run.py --extractor rules --data path/to/held_out.jsonl

Replays the 300 labelled conversations through the real state machine, guards,
validation and write path against a recording TMS, then prints exact-outcome
accuracy, a confusion table, and every failure with the turns that caused it.

`--data` scores a different file with the same machinery, for a held-out set,
and prints which file it read. Without it the pilot pack is scored. The
classifier and the labels are the same either way.

The keyword baseline scores 89.0% (267/300) with no model at all. What is left
is 12 prepaid cases, 9 refusals, and 12 off-topic turns, which is the part the
model is actually for.

That number was 73.0% before a code review found that the confirmation matcher
was tearing Devanagari words in half, so every Hindi and Tamil "yes" was being
dropped and handed to a human. The model was never the bottleneck for those 33
conversations; a tokeniser was.

## Running it

    cp .env.example .env        # fill in TMS_API_KEY and LLM_API_KEY
    uvicorn app.main:app --reload

The two endpoints the evaluator calls:

    POST /api/eval/conversations          {"awb": "...", "tms_api_key": "..."}
    POST /api/eval/conversations/{id}/messages   {"text": "..."}

And the pages for a person: no JavaScript, and not one of them able to write to
the delivery system. All read-only except the desk's takeover, which changes the
conversation and nothing else:

    GET /conversations   every conversation in the store, newest first
    GET /conversations/{id}  one conversation, turn by turn, with its writes
    GET /dashboard       the client's four numbers, and the ones we cannot compute
    GET /eval            the last harness run, from the committed report
    GET /writes          every attempted write, its key, and the answer
    GET /queue           the conversations that need a person, oldest first
    GET /insights        the pilot pack's events by reason code, brand and city
    GET /suppressions    who asked us to stop, on what words, and when
    GET /guards          the nine nasty cases, run against the real code
    GET /templates       every customer string, in every language, by stage
    GET /export.csv      the same list as CSV, streamed, allowlisted columns

And the one route that changes a conversation, which needs the desk key:

    POST /conversations/{id}/takeover   a person holds it; the machine stops

The two that carry customer data are masked by default: a phone number keeps its
last two digits, and a message that reads as an address is not shown at all. The
client's desk sees the full record, and proves it holds the key:

    DESK_KEY=<long random value> GET /conversations?key=<the same value>
    DESK_KEY=<long random value> GET /export.csv?key=<the same value>

The insights page renders `data/pilot/insights.json`, which
`python scripts/insights.py` builds from the 2,000 events. A test recomputes it
and fails if the two disagree.

The evaluation page renders `eval/report.json`. Regenerate it with
`python eval/report.py` and commit the file; the harness never runs inside a
request, because replaying 300 conversations on a 512 MB instance would time out
or be killed.

The key is compared in constant time, and a correct one sets an eight-hour
HttpOnly cookie so following a link does not need it again. A wrong key is not an
error: the page stays masked. With DESK_KEY unset there is no desk view at all,
and the page says so in one line. For a demo, set DESK_KEY on the host and open
the page with ?key= that value; nothing else about the pages changes.

The TMS key comes from the request and is held in memory only: it is never
written to the database or to a log line, because the brief makes that a legal
requirement.

## Known limits

**Storage is Postgres on the host, a file without it.** `DATABASE_URL` selects
`app/pg.py`; unset, the store is the SQLite file `store.py` writes. Both return
the same row shapes, so nothing above them knows which one is in use. Without
`DATABASE_URL` on Render's free plan the filesystem is ephemeral and a redeploy
loses the conversation table, so an in-flight conversation would answer 404
after a restart. The Postgres paths are covered by `tests/test_pg.py`, which
skips itself unless `DATABASE_URL` is set, so run it once before a deploy is
trusted.

**One process.** The conversation lock is in memory, so two instances behind a
load balancer would not exclude each other. The idempotency key still protects
the TMS, because it is derived from the request rather than from the lock.

## The five things that may be written

    reattempt        a new delivery date and slot
    address_update   a corrected address
    prepaid          customer pays online instead of cash
    rto              return to origin
    opt_out          customer asked to stop being messaged

Nothing else touches the delivery system. `no_promise`, `close_politely`,
`redirect`, `no_reply` and `suppressed` record an outcome and write nothing.
