# Twenty-minute walkthrough

Five beats, in this order. Each one is a thing on the screen, not a slide. Total 20 minutes
with two minutes of slack inside the last beat for the first question.

The one sentence to keep landing: **the model reads; the code acts.** Say it at 2:00, show it
at 6:00, prove it at 10:00, and let them try to break it at 12:00.

---

## 0:00 - 2:00 The problem, in her numbers

Open the root page. Do not narrate the page yet; it is there so they can see the shape of the
thing while you talk.

> About eighteen percent of cash-on-delivery shipments fail on the first attempt. A forty-person
> desk calls those customers from a spreadsheet and reaches about a third of them, usually after
> the courier has already marked the parcel for return. Every return costs the brand one hundred
> and fifty to two hundred rupees in two-way freight, and brands are leaving over it.
>
> The brief asks for four things: reach every customer within thirty minutes, fix what can be
> fixed, write the result back into the courier's system, and let the desk see everything and
> take over.

Point at the numbers table on the root page.

> Everything on this page is measured by a harness in the repo, not asserted. I will come back
> to it.

## 2:00 - 6:00 One rescue, live

Send the opening for a fresh AWB. Have this ready in a terminal, and say what it is before
you run it: "this is the same call their system would make when the courier marks a failure."

    curl -s -X POST https://ndr-rescue-w74i.onrender.com/api/eval/conversations \
      -H 'content-type: application/json' \
      -d '{"awb":"<a fresh AWB from the sandbox>","tms_api_key":"<the sandbox key>"}'

The customer gets one message, in the language on their record, falling back to the language of their city, and to English after that.

Now reply as the customer, in Hinglish, with a date and a slot but no ceremony:

    curl -s -X POST https://ndr-rescue-w74i.onrender.com/api/eval/conversations/<id>/messages \
      -H 'content-type: application/json' -d '{"text":"kal shaam 6 baje bhej do"}'

> Watch what it does: it does not book. It reads back what it understood and asks me to confirm.

Confirm. It books, and says so.

Now open `/conversations/<id>` on screen.

> This is the audit view, and it is the page I would want if I were the desk. Every turn: what
> the customer said, what the machine read out of it, which rule fired, what state it moved
> from and to, and the one write, with the idempotency key it used.

Point at the key.

> That key is the whole duplicate story, and I will come back to it.

## 6:00 - 10:00 The three things it must never do

Open `/guards`.

> A model can be talked into anything. So the rules that must never fail are not in the prompt,
> they are functions, and this page runs the real ones.

Click Sunday, the five-digit pincode, the refund, STOP, and "stop wasting my time".

> Sunday is refused because nobody delivers on a Sunday. Five digits is refused because a
> pincode is six. A refund is caught before the model is even consulted. STOP suppresses and
> the customer is never messaged again. "Stop wasting my time" is not an opt-out: the guard lets
> it through, the machine asks one clarifying question and the conversation stays open, because
> being rude is not the same as unsubscribing.

Then use the "try your own" box with something they suggest, or with `15% off if I pay online
now` if nobody suggests anything.

> That one is a real bug the evaluation found this week. The money guard matched whole words,
> and a percent sign is not a word, so a discount question sailed past the rule that has to
> hold. It is fixed and tested now.

Point at the known limitation row at the bottom.

> This row is a limitation and it is on the page on purpose: we check that an address is
> complete, not that it exists. A house number that does not exist will pass. The desk corrects
> it, and I would rather show you that than have you find it.

## 10:00 - 13:00 The duplicate, and the failure

Send the same confirmation twice.

    curl -s -X POST .../messages \
      -H 'content-type: application/json' -d '{"text":"haan sahi hai"}'

> Nothing happens, and that is the answer. The conversation has already finished, so the second
> message is answered from the record, not re-processed: no second write, no second booking. A
> customer who taps send twice cannot book twice.

Open `/writes`.

> One row for this conversation, one attempt, one key. The duplicate never reached this page,
> because it never reached the delivery system.

> The key matters in a different case, and it is the one that scares me: we send the write and
> never hear back. It might have landed. So we do not retry, because a retry is how a courier
> ends up with the same parcel twice in his run. The write is recorded as unknown, it goes to a
> person, and the key is kept, so if they retry, the courier's own deduplication catches it.

> I cannot create that failure live without breaking your sandbox, so it is one of thirteen
> tests instead: the same event twice and concurrently, a write whose response never arrives, a
> restart between the write and the reply, a malformed model reply, STOP followed by another
> message, a takeover arriving mid-turn, two customers interleaved, a change of mind after the
> booking, a message that arrives after the conversation ended, a provider outage, a timeout
> before the write, two slots at once, and an illegal state move that hands off instead of
> raising.

Open `/queue`.

> And this is where anything the machine is not sure about ends up, oldest first, with the
> machine's own reason on the row. Read-only by design: the only action here is taking one over,
> which records who holds it and stops the machine answering. After that the conversation is a
> person's.

## 13:00 - 17:00 The numbers, and where they are weak

Back to the root page, the table.

> Two sets. The first is 300 labelled pilot conversations; the second is 50 written
> independently by a model that never saw our failures, so nobody here has tuned against it.
>
> With the model reading: 100% on the first, 92% on the second. With no model at all, just
> keyword rules: 89% and 78%. The second number in each pair is the honest floor, and the
> second set is the one to plan against, because the first is the set the machine was built
> against.
>
> Zero wrong actions in all four runs. That is the number I care about most: no write, and no
> decision that writes, that the label did not ask for.

If they ask about the 100%:

> It means the machine and the labels agree, which is a check on the machinery. It is not
> evidence about a new customer, and I would not quote it on its own.

Tamil:

> The keyword baseline is 75% on Tamil against 95% on Hinglish. The model is five for five on
> the held-out Tamil rows. That gap was vocabulary, not machinery: Tamil is agglutinative, and
> the baseline matched stems that the inflected form does not contain. The fix is the model,
> not a longer word list, and I did not add words to flatter the number.

The row that says "not measurable yet":

> Re-attempt success needs the courier's next run, which we do not see. I could have put a number
> there. It would have been invented.

Cost per rescue is a model rather than a bill, and the page says which is which:

> Model spend is measured: 235 calls across the 300 conversations, the prompt and the reply
> measured, the published price. Divided by the conversations that are rescuable, that is about a
> paisa a rescue. The range, thirty-five paise to three rupees thirty-eight, is hosting and
> nothing else: the free plan against a paid instance, at the pilot's volume against ten times it.
> That is the honest width, and it is one assumption wide.

## 17:00 - 20:00 What I would do next, then questions

> With four weeks: per-brand policy as configuration rather than code, so a second client is a
> data change; and the cost per rescue instrumented properly, because that is what finance asks
> for before they approve anything larger.
>
> The thing I would not claim is that this cuts your RTO. That takes four weeks of your data,
> and a pilot week cannot show it.

---

## Questions they will ask, and the answers

**Why use a model at all when keywords get 89%?**
Because the misses are the part that costs money. On the 300, the keyword version hands 21
conversations to a human. On the 50 it has never seen it gets 78% where the model gets 92%. The
model is not there to be clever, it is there to read Tamil and Hinglish phrasing a word list
cannot.

**Why did accuracy drop from 100% to 92%?**
Because the first set is the one the machine was built against. The second was written by
something that never saw our failures. The drop is the measurement working, not the system
failing.

**The delivery system accepts the write but the response times out. What happens?**
Nothing is retried. The write is recorded as unknown, the conversation goes to a person, and
the idempotency key is kept so that if they retry, the courier deduplicates. A duplicate
booking costs the brand money and the courier a penalty, so the safe failure is a human, not a
retry.

**Two messages arrive at once?**
One conversation per NDR, a per-conversation lock around the turn, and an idempotency key
derived from the request rather than generated. The lock is in-process, which is what one
instance is; two instances would need the lock in the database, and the README says so. Two identical messages produce one write; there
is a test that fires them simultaneously through a barrier and asserts one call reached the
delivery system.

**How do you stop it replying after a person takes over?**
The takeover takes the same lock the turn takes, so a claim that lands mid-turn is not
overwritten. After it, the flow answers nothing for that conversation: no reply, no write, no
state change. The customer's message is still recorded so the desk can see it.

**Does "zero wrong actions" prove it is safe?**
No. It is zero observed in 350 conversations, and with zero in fifty the true rate could still
be a few percent. What is structural is the other half: no model output reaches a write without
a guard and a validation deciding it should.

**How is customer data protected?**
Three layers. Phone numbers and emails are masked before any text reaches a model. An address
turn never reaches a model at all: while an address is expected, the message is parsed locally,
and a message with no house number in it gets a question rather than being passed on. On the
pages everything is masked by default - a phone number keeps its last two digits, address fields
inside a stored body are replaced, a shipment id keeps its last four characters - and the full
record needs the desk key. That key is a demo key for a deployment that holds only synthetic
pilot data, which is why it is in the README instead of a secret.

**What would you change for two thousand brands?**
Policy per brand as configuration, a cost meter per conversation, and a soak test against the
real sandbox rather than a recording one. The architecture already separates the three: the
model reads, the policy decides, the client writes.

---

## Before you start

- Open the live URL once, five minutes early. The free instance sleeps, and the first request
  can take twenty seconds or more to wake. The scheduled sweep call doubles as the keep-warm
  ping, so the page is usually already awake.
- Have the terminal block ready with the AWB and the key already in it, so nothing is typed live.
- Have a second AWB ready in case the first conversation is already in the store.
- A dozen back-to-back starts spend the sandbox's whole minute: it allows thirty requests a minute and
  a start costs two, so the last one waits about half a minute. That is the client's rate limit, not
  the agent thinking. The organisers' tests each bring their own key, so this only bites a single run
  that starts many conversations at once.
- A restart between the two calls no longer breaks the thread: the TMS key is stored with the
  conversation, so a reply that lands in a new process still has it. If a message call ever
  answers 400 "tms_api_key is required", the conversation was started by a build older than this
  one; re-send the opening call for the same AWB, which returns the same conversation rather than
  starting a new one.
- Record a backup run of the whole thing the day before. If the network dies, play it and talk
  over it.
