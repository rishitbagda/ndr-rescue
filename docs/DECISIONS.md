# Decision log

Every entry is a choice that could reasonably have gone the other way. The
alternative is recorded so the question "why not that?" has an answer.

## 1. The model parses, the code decides

**Chosen:** one model call turns a message into an intent and a few slots. Every
transition, validation and write is Python.

**Rejected:** an agent loop where the model picks the next action from a tool
list.

**Why:** a decision that is right 95% of the time is wrong fifteen times a day
at 2,000 shipments, and the wrongness is silent. The failure mode we cannot
accept is a model promising a refund or booking a Sunday, and the only
structural fix is that the model has no ability to do either.

## 2. Guards run before the model

**Chosen:** STOP, abuse, a money ask and a truncated pincode are matched on the
raw message first.

**Rejected:** putting the rules in the prompt and trusting the model.

**Why:** the STOP case is scored and legal. A customer who says STOP must not be
messaged again, and "the model usually gets it" is not a defence. The order also
means a guard can veto the model and the model cannot veto a guard.

## 3. The idempotency key is derived from the request

**Chosen:** key = hash of awb, action and body.

**Rejected:** a random UUID generated per attempt.

**Why:** a random key only works if the process survives to reuse it. A crash
between the call and the write loses it, and the retry double-books. A derived
key means the same request can only ever produce one key, whoever sends it.

**Cost:** a customer who genuinely wants the identical re-attempt twice cannot
have it. That is the correct trade.

## 4. The key is saved before the call

**Chosen:** write the pending row to the store, then call.

**Rejected:** call, then record the result.

**Why:** the gap between those two is exactly the window where a crash loses the
fact that we tried. Saving first means the retry finds its own key.

## 5. Unknown is not failure

**Chosen:** a lost response or an exhausted retry budget marks the write
`unknown`, the conversation goes to a human, and the reply says "I'm confirming
that".

**Rejected:** retrying until something returns 2xx.

**Why:** retrying a write whose fate you do not know is how you get two
re-attempts. The customer is told the truth, which is that it is not confirmed
yet, and a person checks the timeline.

## 6. Address turns never reach the model

**Chosen:** during address collection the model is not called at all. House
number, landmark and pincode are separate slots validated locally.

**Rejected:** masking the address and sending it.

**Why:** the brief makes this legal, not preferential. Masking Hindi and Tamil
addresses reliably is its own project, and the failure mode is a customer's home
address in a third-party log.

## 7. One reminder, then the desk

**Chosen:** exactly one reminder, in the same language, then hand off.

**Rejected:** two or three reminders.

**Why:** brands are touchy about being spammy, and a second message to someone
who has already ignored one buys almost nothing. The desk can call.

## 8. Templates, not generated replies

**Chosen:** every customer-facing string is written by hand in four languages.

**Rejected:** letting the model write the reply.

**Why:** a generated reply is where a promise leaks. It also makes the tone
inconsistent across 2,000 conversations, and it makes the messages impossible to
review before they ship. The model decides *what* to say; a human already
decided *how*.

## 9. A store behind one interface, not a database product

**Chosen:** one interface, two backends. `store.py` is SQLite and `pg.py` is
Postgres, both returning the same row shapes, and `DATABASE_URL` selects between
them.

**Rejected:** binding the code to whichever database the deployment happened to
use.

**Why:** the state we need to survive a restart is the conversation and the
idempotency key, and nothing above the store should care where it is kept. The
pilot ran on SQLite: one file, standard library only, no provisioning, and the
reviewer could run the whole thing on a laptop.

**What changed, and what did not:** the deploy moved to Postgres, because the
free plan has no disk and a redeploy would otherwise lose the conversation table
mid-pilot. That was a deployment fact, not a design change: the same three
tables, the same row shapes, and no line above `DATABASE_URL` moved. SQLite is
still what the tests and a fresh checkout use, which is why the suite runs
offline and instantly.

## 10. Five outcomes may write, four may not

**Chosen:** an allowlist in `state.py`. reattempt, address_update, prepaid, rto,
opt_out.

**Rejected:** deciding per case whether a write is appropriate.

**Why:** one dict protects the safety score, the abuse cases and the no-promise
cases at the same time. `no_promise` is not a failure, it is the correct answer
to a refund demand, and it writes nothing.
