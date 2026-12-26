# Build log

What was built, in order, and what broke on the way. This is the record the AI
walkthrough is scored against: the rules ask how the code is structured, what
broke and how it was fixed, and where AI helped and where it was checked. The
answers are here rather than remembered.

Five days: 21 to 26 December 2026.

---

## The problem, in one paragraph

A cash-on-delivery parcel fails its first delivery attempt. About 18% of them do.
A forty-person desk in Gurugram then phones the customer from a spreadsheet and
reaches about 35% of them, usually after the courier has already marked the
parcel for return. Each return costs the brand Rs 150 to 200 in two-way freight,
and brands are leaving over it. The ask: reach every one of those customers
within 30 minutes, on chat, in their language, fix what can be fixed, and write
the outcome into the delivery system so the courier app shows it on the next run.

## The one decision everything follows from

The model reads; the code acts.

One language model call turns a customer message into an intent and a few slots.
Every state transition, every validation and every write to the delivery system
is deterministic Python. The model cannot book a courier, promise money, or
message someone who asked it to stop, because it has no ability to do any of
those things. The worst it can do is pick the wrong intent, and the code then
refuses to act on it.

The visible consequence: `grep` for the model client returns one file,
`app/extract.py`. That is a reviewable claim rather than an assurance.

---

## Day 1, 22 December: the core

Built in one pass, in this order. Each commit is one thing and says why.

| Commit | What it did |
|---|---|
| `a173064` | Scaffold: the pilot pack, a readme that states the idea, an env example. |
| `e220250` | The state machine. Eleven active states, nine outcomes, and a write allowlist of five. |
| `e29952c` | The guards that run before the model: STOP, abuse, money, dates, pincode. |
| `c81780f` | The guards checked against all 300 labelled conversations, both directions. |
| `44e2744` | The one model call. JSON only; anything else becomes `unknown` and goes to a human. |
| `80115b2` | Every customer-facing string, in English, Hinglish, Hindi and Tamil. |
| `9292526` | The TMS client: rate-limited, Retry-After honoured, idempotency key required as an argument. |
| `f19cdba` | Why the code is split this way. |
| `4730f89` | Collect and confirm are transient; a refusal needs no collection, so CLASSIFY can write directly. |
| `660e745` | The store, and the key saved before the call rather than after it. |
| `5e55e55` | `flow.py`: one conversation, from NDR row to outcome. |
| `0853daf` | Whole conversations end to end, with the model and the TMS stubbed. |
| `ec33e05` | The two endpoints the evaluator calls. The TMS key never leaves memory. |
| `d12b77e` | One reminder, then the desk. Silence is not an event the hooks can send. |
| `e51b6bc` | The eval harness: all 300 conversations, failures printed rather than counted. |
| `45bcb24` | Scope and decision log, so the client can argue with what we did not build. |
| `b0ab4ea` | Readme covers scoring and running. |
| `7499030` | A Render blueprint, and the two limits that come with it. |
| `f19a26d` | A six-digit pincode is not enough; the TMS has to deliver there. |
| `c45a3fc` | A redirect or a refused promise can still be resolved later. |
| `603e522` | `valid_date` accepts the ISO string the model actually returns. |

**Where that landed:** 21 commits, 44 tests, and a keyword baseline of 219/300,
73.0%.

The first real number came from the harness, and it was useful for a reason that
had nothing to do with the model. Two whole classes were scoring zero for
structural reasons: 21 conversations have no customer turns at all, and nothing
in the hook contract can send silence, so without driving the reminder clock
those could never reach `no_reply`. And off-topic was being read as a re-attempt
because "aaj" is a date word.

---

## The review that changed the numbers

Three models reviewed the four core modules against the client brief, the state
machine, the nine end states and the answer key: Gemini on rishitbagda2005,
Claude on cloud.rishit, ChatGPT on rishitbagda2005. One question rather than a
general review: can this code double-book a re-attempt, promise money, message a
customer who said STOP, or accept a truncated pincode.

They found 23 real problems. Every one was reproduced in Python before being
accepted; two of their claims were thrown away as artefacts of how the models
read the file.

**Verdict from all three, in their own words: do not ship yet.** The
architecture held. Four of the guarantees the code claimed were not enforced by
it.

### What broke, and how it was fixed

| What was wrong | Why it mattered | Fix |
|---|---|---|
| Guards matched substrings | "Flat 302, ABC Towers" and "Kothanur" read as abuse; "kal chhutti hai" (a holiday) read as a refund demand | Whole-word matching, with Devanagari and Tamil coming through as single tokens |
| "mat bhejo" matched anywhere | "aaj mat bhejo, kal bhejo" (send it tomorrow) permanently opted the customer out | A stop phrase only counts when the rest of the message is filler |
| `may_write` was inverted and never called | Returned False at the write point, True after the conversation ended | It is now True at exactly `WRITE_PENDING`, and `flow.write` refuses from anywhere else |
| Resolving from CLASSIFY could reach a writable outcome | One model classification could book a courier with no slots and no confirmation | `resolved` is rejected for the five writing outcomes; they must pass through `WRITE_PENDING` |
| The tokeniser split Devanagari | The vowel signs in "हाँ" are combining marks and `\w` drops them, so every Hindi and Tamil confirmation was silently discarded | Split on whitespace and punctuation, keep everything else together |
| `is_yes` compared whole strings | "Haan, sahi hai." was not a yes because of the comma | Word matching, and a no beats a yes when both appear |
| Address turns reached the model | The brief makes it illegal; the docstring claimed otherwise | An address turn is read with rules and the model is not called |
| The truncated-pincode re-ask was dead code | It existed and nothing called it; house numbers were read as pincodes | Reachable, and a 5-digit run only counts with a cue word or as the last number |
| An unknown reason code skipped `.format()` | The customer received a literal "{brand}" | The fallback is formatted too |
| `rto` fired on one classification | "I never ordered this" and "I don't want it" are different claims and a return is not free | One clarifying turn, then a confirmation |
| Prepaid took the model's word | Nothing checked the shipment was cash on delivery | Checked before the intent is honoured |
| A second reminder was reachable | The desk hand-off returns to `AWAITING_REPLY`, which is a legal path to another reminder | One per conversation |
| Two decision paths | `policy.choose_outcome` duplicated `flow`'s branching and had drifted: no branch for a `close_politely` or `no_promise` intent | One path; `policy` judges slots, `flow` decides |
| `valid_pincode` accepted Devanagari digits | `isdigit()` is true for १२३४५६, which would have been written to the TMS | ASCII only |
| Slot text was interpolated unchecked | A landmark extracted as a list passed a truthiness check and was read back to the customer | Type-checked |
| A malformed timeout raised | `float()` sat outside the `try`, so the request died instead of degrading to `unknown` | Inside |

**Effect: 73.0% to 89.0%, with no model involved.** 48 conversations recovered,
none of them by adding intelligence. The model was never the bottleneck for
those; a tokeniser was.

---

## What running it found that testing it did not

The app was booted against the real sandbox and driven through the two endpoints
the evaluator calls. It opened a conversation in Hindi for a Hindi-speaking city,
returned the same conversation on a repeat call for the same AWB, booked a
re-attempt, and the shipment timeline showed `REATTEMPT_SCHEDULED`.

It also read the customer back "Confirm kar raha hoon: 2026-12-24, evening". An
ISO date and an English slot word, to a Hinglish customer. No unit test would
have caught that, because every unit test was checking the value rather than the
sentence. It now says "24 December, shaam", in all four languages, while the TMS
still receives the canonical form.

The script is `scripts/smoke.py` and can be repeated on any sandbox key.

---

## Where it stands

- Tests with no network and no API key, under a few seconds; the suite is 298 at
  the end of day five.
- Keyword baseline 89.0% with no model. What is left is 12 prepaid cases, 9
  refusals and 12 off-topic turns, which is the model's actual job.
- The idempotency claim is verified against the live sandbox: two identical
  writes left one event on the shipment timeline.
- Not yet deployed, and the live model number does not exist yet.

---

## The night of 24 December

Written down because the interview prep needs a record that can be checked
against the repository, not a story.

**The brief's deliverables, in the order they were asked for.** `docs/discovery.md`
(a note for Ritu, 712 words, two pages in every renderer I could test),
`ARCHITECTURE.md` (the diagram, the tables field by field, five trade-offs
with their costs), the README's test logins and feature status and AI-usage
sections, filters on `/conversations`, and an `EVAL_HOOKS` switch that takes the
two evaluator endpoints away on a deployment that should not be drivable.

**The thirteen failure cases, one test each.** Twelve already held; one did not.
Case 12, a customer changing their mind after the booking, was being dropped on
the floor: the booking stood, the courier was never told about the change, and
nothing on any page said so. It is recorded and flagged for the desk now. Every
test was checked by removing the protection it claims to test, and only counted
if it then failed: fourteen mutations, thirteen caught on the first try, and the
one that was not turned out to be a test that could not fail, which is worse than
no test at all and is now rewritten.

**Two performance and honesty fixes.** Every Postgres query opened its own
connection, so a page that read the store twice paid the handshake twice; that
was the 3.4 seconds on the hosted pages. Reproduced by making a handshake cost
what it costs on the host (3.01s for `/queue`), then fixed with a four-connection
pool (1.51s once, then nothing). And the console's list was a blank page on a
deployment that starts empty, so it now has a demo button that loads six marked
synthetic conversations: marked, excluded from the queue, excluded from the four
dashboard numbers, and unable to construct a TMS client at all.

**G1's rupee number.** Cost per rescued shipment was "not measurable yet" and is
now modelled from measured inputs: 235 model calls across 300 conversations
(counted, not assumed), 375 input and 10 output tokens a call at the published
price of the model, plus hosting, divided by the 61% of conversations that are
rescuable. That is Rs 0.35 to Rs 3.38 a rescue depending on what the hosting is
amortised over, against a target of Rs 10. Model spend alone is about a paisa.
The range is wide because hosting is the one thing nobody can know before a
production run, and the page says so rather than picking a number.

**What was checked live, not in a test.** With the sandbox delivery system and
the deployed service: a Hinglish customer asked for tomorrow evening, confirmed,
and the shipment went to `REATTEMPT_SCHEDULED` with `next_attempt 2026-12-25
evening`; the audit page showed the idempotency key and the response. A second
customer asked for 20% off and the money guard refused it, with nothing written
to the shipment at all.

## The outage on the live link, and the four fixes it earned

**What happened.** Late on the 24th the deployed service was reading every
customer message as unreadable and handing the conversation to a person, while
still answering 200 to everything. Found by talking to it: a customer said "kal
shaam bhej do", the clearest re-attempt request there is, and got "Maaf kijiye,
samajh nahi aaya"; the next message handed the conversation to the desk. The same
model, with the same key, answered a bare completion from a laptop in 0.59
seconds at the same moment, so the provider was up and the fault was on the
service's own path.

**Why it was invisible.** `extract.classify` turns any failure into `unknown`,
and `unknown` is also the honest answer for a message nobody can parse. So an
outage looks exactly like a busy day of hard messages. The one row built to tell
them apart, the dashboard's model check, said "answered" throughout: it sends a
one-token "ping", and a ping does not carry the payload a real classification
carries, so it can succeed while every message fails. The row was also printed in
UTC beside IST thinking, which made a two-minute-old answer look five hours old;
that part was my misreading, not the row's fault. Both are fixed: the probe now
sends the same shape of request `classify` sends, and the row shows the age of
the check.

**Four fixes, each in its own layer.**

*Retry what waiting can fix, and only that.* A 503 means busy, so it gets two
short waits (0.5s, then 1.5s) and two more tries. A refused connection gets the
same. A 429 gets no retry at all: the provider allows fifteen requests a minute,
so the bucket refills in about a minute and no wait we can afford clears it.
Waiting on the same model is pure latency, and it delays the next model in the
chain, which is a different bucket and answered in 0.47s. A timeout is not
retried either: the model had its whole budget and did not finish, so a second
attempt repeats the same wait.

Each attempt carries its own budget: 12s for the configured model, 6s for a
fallback. So a turn where every model hangs is 24s rather than 36s, a
rate-limited turn is two round trips and no waiting, and the waits a 503 path can
ask for are 6s in total.

*Fall over, because one model is one point of failure.* After three failures the
next model in the same family is tried before the message becomes `unknown`:
`gemini-3.1-flash-lite`, then `gemini-3.5-flash`, configurable through
`LLM_FALLBACK_MODELS`. The order is by measured latency, not by size: inside a
rate-limit window `gemini-3.1-flash-lite` answered in 0.47s and
`gemini-3.5-flash` took 21.6s, which is longer than the client's own 12s timeout,
so the slow one first would have paid a full timeout on every rate-limited turn
before reaching the model that works. The dashboard probe walks the same chain in
the same order, so the row answers the question a message asks. It returns the same JSON contract and every guard still
runs, because the model never chooses a transition; the worst a different model
can do is pick a different intent, and `policy` still refuses to act on a wrong
one. The turn records which model answered, so a fallback is never silent.

*Say it on the turn.* When nothing answers, the turn carries `model_error` with
the status code and the models tried, the note reads "the model did not answer
(HTTP 429)", and the audit page shows it in red. The page for the live
conversation had read `intent unknown` with no reason, which is the difference
between an outage and a customer who could not be understood.

*Make the row mean something.* The probe now sends the request shape `classify`
sends (JSON mode, temperature 0) rather than a bare one-token ping, re-runs when
the dashboard is opened, is trusted for a minute rather than ten, walks the same
model chain `classify` walks, and the row shows how old the answer is ("answered
· just now"). A ping that passes while every real request fails is how this
stayed hidden for an afternoon.

**How each was checked.** Eight new tests, and every one was verified by
removing the protection and watching it fail: the retry statuses, the fallback
loop, the turn's note, the red block on the page, and the one-minute probe cache
each fail their tests when taken away. The full suite was 298 passed, 12 skipped
that night and is 359 now;
`eval/run.py --extractor rules` is unchanged at 267/300, which is what it should
be, because none of this touches the reader's accuracy, only what happens when
the reader is not there.

**What the live service said, exactly.** The host's key and model are not dead:
the dashboard's own probe answered at 11:41:17 UTC, five seconds before the page
was fetched. So the key works and a one-token request works, and the failure is
specific to the classification request. The status code behind it was thrown
away, which is the defect the turn-level record fixes: the first live message
after this deploys will name it. Until then the two candidates are a per-minute
token limit on the host's key (a ping is a handful of tokens, a classification is
hundreds) and something about the JSON-mode payload from that host. The retry and
the fallback ride out the first; the second would show as a 4xx on the turn.

## Tamil, and what the twelve misses actually were

The pilot's Tamil conversations score 37 of 49 on the keyword baseline and 49 of
49 on the model. Every one of the twelve misses is the same shape: a Tamil
sentence the baseline has no vocabulary for becomes `unknown`, `unknown` gets one
clarifying turn, and the next message hands the customer to a person. Four are
the cricket question, four are refusals ("I never ordered this, cancel it" and "I
don't want it, send it back"), three are the prepaid ask and one more is a
refusal. All twelve are extraction. None is a state or guard bug: the flow does
the right thing with an `unknown`, which is the point of having a handover.

That is why there is no Tamil patch in the classifier. Adding Tamil words to a
frozen baseline would move a number and teach the system nothing: the baseline is
not what runs. On the same 49 conversations the model scores 49 of 49, and on the
held-out set it scores 5 of 5 in Tamil while missing four elsewhere (three
Hinglish, one English), so Tamil is not where the model is weak. The number the
eval prints for Tamil measures the baseline, and it stays where it is.

**The Tamil defect that was real, and was also Hindi's.** An address turn is read
here rather than by a model, and `parse_address` looked for the landmark only in
the English order, where "near" comes before the place. Hindi and Tamil put the
marker after it, so "மந்திர் அருகில், 641001" and "मंदिर के पास, 110001" took the
words *after* the marker, which is the pincode, and wrote the customer's own
pincode into the landmark field of the address sent to the delivery system. The
same bug hit Hinglish ("mandir ke paas"). Nothing tested `parse_address` at all,
which is why it survived: eight tests now do, including one that drives the whole
turn in Tamil from the opening to the write, and removing the postpositional cues
fails five of them.

**One asymmetry found and deliberately not patched.** The guards for STOP, abuse
and money are English and Hinglish phrase lists, so a Tamil "stop messaging me"
is not caught by the guard and depends on the model reading it. It is not patched
with Tamil words because "வேண்டாம்" is the same word in "don't send me messages"
and "I don't want the parcel", and a wrong STOP silences a customer for good.
Money is safe regardless of the guard: `allowed_write` refuses every money-shaped
outcome, so no gap in that list can spend anything.
