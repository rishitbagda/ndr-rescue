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
    app/sweep.py      the clock: one reminder, then the desk
    app/main.py       HTTP routes

    data/pilot/       the 300 labelled conversations and 2,000 NDR events
    eval/run.py       replays data/pilot and scores the outcome
    tests/            pure-function tests, no network
    docs/DESIGN.md    why it is split this way
    docs/discovery.md the discovery note: users, today's process, metrics, scope, risks
    ARCHITECTURE.md   diagram, data model, trade-offs

## Reading order

`docs/CLIENT_NOTE.md` first: one page, written for the client, no code. Then
`docs/WALKTHROUGH.md`: the twenty-minute demo, five beats, with the questions a
judge asks and the answers. Then `state.py`, then `policy.py`. Those two are the
whole design and they take about five minutes. Everything else is plumbing
around them.

## Running the tests

    pip install -r requirements.txt
    pytest -q

No network, no database, no API key needed. The whole suite runs in about ten
seconds, most of it starting the app for the page tests; the Postgres tests skip
themselves unless `DATABASE_URL` is set.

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

## Test logins

There is one login: the desk key. It unlocks the unmasked view of every page.

    DESK_KEY on the deployed instance:  xx4YAsHJDDM1ssTlabhP2AMNh5XSbrSx

Open any page with `?key=` and that value, or just the front page:

    https://<the live link>/?key=xx4YAsHJDDM1ssTlabhP2AMNh5XSbrSx

It is a demo key for a deployment that holds only synthetic pilot data, which is
why it is in this file. Without it every page is masked: a phone number keeps its
last two digits and a message that reads as an address is not shown at all. The
key is compared in constant time, and a correct one sets an eight-hour HttpOnly
cookie so following a link does not need it again. With `DESK_KEY` unset there is
no desk view at all and the pages say so.

There are no other accounts, no passwords and no user table: the ops console is
read-only apart from the desk's takeover and the demo button, and the eval
endpoints take a TMS key per request rather than a login.

The two endpoints the evaluator calls:

    POST /api/eval/conversations          {"awb": "...", "tms_api_key": "..."}
    POST /api/eval/conversations/{id}/messages   {"text": "..."}

Those two are the only routes that move a conversation on demand. (`/webhook`
and `/cron/poll` can also start one, for the delivery system; neither can move a
conversation past its opening.) One variable switches the evaluator's pair off:
set `EVAL_HOOKS=0` and both answer 404 like any unknown path, while every page,
the desk and the delivery system's own routes stay up. It is on by default, so a
fresh checkout answers the grader with no configuration, and `.env.example`
carries it with the comment.

And the pages for a person: no JavaScript, and not one of them able to write to
the delivery system. All read-only except the desk's takeover, which changes the
conversation and nothing else, and the demo button described below:

    GET /conversations   every conversation in the store, newest first, filtered
                         by ?state= ?language= ?brand= ?q= (AWB or id)
    GET /conversations/{id}  one conversation, turn by turn, with its writes
    GET /play            the customer channel: a fresh synthetic conversation,
                         with a reply box that runs the real state machine
    GET /dashboard       the client's four numbers, and the ones we cannot compute
    GET /eval            the last harness run, from the committed report
    GET /writes          every attempted write, its key, and the answer
    GET /queue           the conversations that need a person, oldest first
    GET /insights        the pilot pack's events by reason code, brand and city
    GET /suppressions    who asked us to stop, on what words, and when
    GET /guards          the nine nasty cases, run against the real code
    GET /templates       every customer string, in every language, by stage
    GET /export.csv      the same list as CSV, streamed, allowlisted columns

The one other thing that writes is the demo button on `/conversations`. The
deployed store starts empty and fills as conversations arrive, so a judge who
opens the console before anything has run would be looking at nothing; one click
writes six synthetic conversations, one per state worth looking at, and pressing
it again puts them back to their starting point - a demo that has been played or
swept is no longer the tour it was meant to be. They are marked `demo` in their
own payload and tagged on the list, the queue leaves them out because a demo is
not work for the desk, and the dashboard leaves them out of all four numbers and
says how many it dropped, because a demo counted as a result is the one thing
these pages must never do. The button cannot construct a TMS client, so it
cannot reach the delivery system and reserves no idempotency key.

## Playing the customer

The brief puts a customer channel between the agent and the delivery system, and
`/play` is it: open the link, and you are handed a fresh synthetic conversation -
a real opening message, in AWAITING_REPLY, waiting for you. Type as the customer
and the real state machine answers: the guards, the model, the slot checks, the
read-back, and the outcome. When the outcome lands the page shows the write that
would go to the delivery system, marked **simulated**.

Three limits, so that a public page cannot become a bill or a way to write
anything: twenty-four conversations at most, reused least-recently-first; eight
customer turns in a conversation; and forty replies an hour per visitor. The page
takes no desk key, because a customer has none either, and every conversation it
makes carries `demo` and `play`, so the dashboard, the insights, the queue and
the reminder sweep all leave it alone - a synthetic conversation a visitor replied
to is still not a result.

The four sample replies name a day the delivery system will actually attempt:
today while the evening is still ahead and today is not a Sunday, otherwise the
next day that is not a Sunday. Sunday is the one day the client will not attempt,
so a fixed "tomorrow" would send a Saturday visitor into a re-ask loop on a day
the machine is right to refuse.

**What this proves, and what it does not.** The demo proves the conversation
agent end to end on synthetic data: reading, guards, validation, the read-back,
the outcome, and the shape of the write it would make. It cannot prove a real
write, because it has no delivery-system client to write with. A real write is
what the two evaluator endpoints do, with the evaluator's own sandbox key:
`POST /api/eval/conversations` then `POST /api/eval/conversations/{id}/messages`
reach the real code path and, when the outcome allows it, the real sandbox
tenant - the write is reserved, sent and reconciled, and the response comes back
with it. The demo and the evaluator share every line of that path except the
client at the end of it.

And the one route that changes a conversation, which needs the desk key:

    POST /conversations/{id}/takeover   a person holds it; the machine stops

The two that carry customer data are masked by default: a phone number keeps its
last two digits, a message that reads as an address is not shown at all, address
fields inside a stored body are replaced with `[address]`, and a shipment id
keeps its last four characters. The client's desk sees the full record, and
proves it holds the key:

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

The TMS key is the evaluator's sandbox tenant key. It arrives with the call that
starts a conversation and is stored per conversation, in `conversation_keys`, so
a message turn that lands after a restart still has it: the brief's body for a
turn is `{"text"}` only, so there is nowhere else for it to come from. It is one
tenant's shipments in the sandbox rather than the client's, it is never rendered
on a page, never exported and never written to a log line.

## Feature status

One row per requirement in the brief, with where it lives and how honest the
answer is. "Partial" means part of it works and the rest is named.

| # | Requirement | Status | Where, and what is missing |
| --- | --- | --- | --- |
| M1 | Discovery note (max 2 pages) | Done | `docs/discovery.md` - users, today's process, the four metrics, scope and non-scope, risks |
| M2 | TMS integration: retries, rate limit, pagination, idempotent write-back | Done | `app/tms.py` - backoff with jitter on 5xx and 429, a 28-a-minute bucket, `all_ndr()` following `next_page`, and an `Idempotency-Key` derived from the request on every write |
| M3 | Conversation agent: right opening per reason, four languages, structured outcomes, confirmation, one reminder, polite close | Done | `app/flow.py`, `app/reply.py`, `app/policy.py` - nine named outcomes, all four languages, address with pincode serviceability, prepaid, one reminder then a person |
| M4 | Write-back and timeline | Done | `app/flow.py` `write()`; the timeline is in the conversation payload and rendered at `/conversations/{id}` - every turn, every state change, every write with its key |
| M5 | Ops console: live list with filters, conversation view, takeover, metrics | Done | `/conversations` (state, language, brand, search), `/conversations/{id}`, `/queue` with takeover, `/dashboard` for the metrics |
| M6 | Safety: PII masked in prompts and logs, no refunds or discounts, STOP | Done | `app/extract.py` masks numbers and emails before any model call; address turns never reach a model; `app/policy.py` guards money and STOP; `/suppressions` shows the list |
| G1 | Eval harness on the 300, and cost per rescued shipment | Done, modelled | The harness is `eval/run.py` and the committed reports: 300 pilot and 50 held-out, both extractors. Cost per rescued shipment is modelled, not billed: `app/cost.py` takes the measured 235 model calls across the 300 conversations, the measured prompt and reply size and the published price, and divides by the 61% of conversations that are rescuable. It lands at Rs 0.35 to Rs 3.38 a rescue against a target of under Rs 10, and hosting is the whole width of that range |
| G2 | Config per brand: tone, allowed actions, languages | **Not done** | Policy is code, not data. The honest version needs a brand table and a policy resolver; it is the first thing I would add with four weeks |
| Bonus | Outbound voice call for non-responders | **Not done** | Deliberately out: a voice bot in five days would be worse at the one thing that matters, reading a Hindi sentence |
| Bonus | Pincode serviceability check | Done | `policy.slots_valid` asks `tms.serviceable`, which calls `GET /v1/pincodes/{pincode}` before an address is written. `/guards` shows the refusal for a five-digit and a Devanagari pincode |
| Bonus | Replies in Tamil or Hindi script | Done | `app/reply.py` carries every customer-facing string in English, Hinglish, Devanagari Hindi and Tamil script. `/templates` prints them all |

The two endpoints the organisers' tests use are unchanged in path, request body
and response shape; `tests/test_contract.py` is the tripwire for that and fails on
a renamed key.

## How AI was used

Every line was written with an AI agent under my direction, and I decided what
shipped. Where that mattered, and how each use was checked:

**Where it helped.**

- **The build itself.** The service, the pages, the tests and the evaluation
  harness were written in pair-programming sessions with a coding agent working in
  a clone, one commit per change, with the suite and both evaluations run after
  each one. Nothing was merged that I had not read.
- **The model in the runtime.** `app/extract.py` sends one customer message to a
  model and gets back an intent and slots. That is the whole of its job, and the
  code decides everything that follows. On the held-out set it moved the score
  from 78% to 92% with no wrong actions, which is what a model is for here:
  reading Tamil and Hinglish phrasing a keyword list cannot.
- **A council of models on the plan.** Design decisions were reviewed by a panel
  of models before being built. It ranked failure-mode hardening above new
  features, which is why seven failure cases exist, and it was right about that.
- **The held-out evaluation set.** Fifty conversations written by a model from
  the brief, the kick-off transcript, the label definitions and `state.py` only,
  with no access to our evaluation output or our failures. That is the number that
  is not self-graded.
- **Adversarial reading of my own documents.** The walkthrough and the client note
  were checked line by line against the code by an agent whose only job was to
  find claims that were false. It found four: a duplicate-write beat that
  described courier deduplication that never happens, a ledger claim about a key
  used twice that the code does not produce, a polite-close claim that is actually
  a clarifying question, and a run instruction whose `.env` file was never read.

**Where it was checked, not trusted.**

- The keyword baseline in `eval/run.py` exists so every model claim has a
  no-model number beside it. 89% of the pilot and 78% of the held-out set are what
  the machinery does alone.
- Every number on every page comes from a file the harness wrote, not from a
  sentence someone typed: `eval/report*.json` for the scores, `data/pilot/insights.json`
  for the event breakdown, and the store for the dashboard. A test recomputes the
  insights file and fails if the two disagree.
- The live model was run against both sets, not assumed: 300/300 on the pilot and
  46/50 on the held-out, with the model name recorded in the report.
- The cold rehearsal ran the README's own instructions from a clean clone. It is
  what found that `.env` was never read and that the first eval call answered 500.

**Where AI was deliberately not used.**

- No model chooses a state transition, writes a customer-facing string, or touches
  the delivery system. `app/reply.py` holds every sentence; `app/state.py` holds
  every legal move.
- No model in the guards. STOP, abuse and money are functions that run before the
  model is called, so a prompt cannot be argued out of them.
- No model decides an opt-out on its own. If the model reads `opt_out` and the
  STOP guard does not corroborate it, the conversation goes to a person instead of
  writing: the held-out set found exactly that hole and this is the fix.
- No model in the scoring. `eval/run.py` compares outcomes to labels with code;
  the model's answers are inputs to the state machine, never to the score.
- Nothing was tuned to a number. The one change that made the score worse and
  removed a real bug was kept, and the fixes that came out of the held-out set are
  listed in the commit history with which set found them.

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
