# Discovery note: NDR rescue for Dellivery

For Ritu Malhotra, Head of Last-Mile Operations. Written after reading the client
brief and the kick-off transcript, and after building the thing described at the
end.

## Who is involved

**The NDR desk.** Forty people in Gurugram, led by Fatima. They work a
spreadsheet of failed deliveries and call customers one at a time. Their day is
the constraint this pilot is really about: every call is a person, and the list
is longer than the day.

**The customer.** Someone who ordered cash-on-delivery, missed a courier, and now
has to decide whether they still want the parcel. They write in English, Hinglish,
Hindi or Tamil, often on a phone, sometimes angry, sometimes about something else
entirely.

**Ritu.** Owns the RTO number the brands complain about, and needs a cost per
rescued shipment she can defend to finance.

**Karan, the TMS engineer.** Owns the system we write into. His two warnings shape
the whole build: the API is flaky and rate-limited, and a retried reschedule that
reaches the courier twice gets the courier penalised.

**The brand.** Pays for the freight both ways when a parcel comes back, and is
sensitive about anyone promising money on its behalf.

## Today's process

About 18% of cash-on-delivery shipments fail on the first attempt. The desk works
the resulting NDRs by phone from a spreadsheet, reaches roughly 35% of customers,
and often reaches them after the courier has already marked the parcel for return.
Each return costs the brand ₹150–200 in two-way freight, and brands are leaving
over the rate.

## What success means

The pilot's own targets, from the brief:

| Metric | Today | Target in four weeks |
| --- | --- | --- |
| RTO rate on pilot brands | 31% | below 24% |
| Re-attempt success | not measured | above 70% |
| Median time to resolve | a phone queue | under 2 hours |
| Cost per rescued shipment | not measured | under ₹10 |

Two of those four cannot be measured inside a pilot week, and the build says so
rather than inventing them: re-attempt success needs the courier's next run, and
cost per rescue needs a month of model and hosting spend. What the pilot can
measure, it does: every conversation, its outcome, whether a human took it, the
time from first message to last, and how many writes went to the TMS.

The number I would watch in week one of a real rollout is not accuracy. It is the
ratio between **wrong actions** (a write the customer did not ask for: it costs
the brand money) and **handoffs** (a human takes a conversation the machine could
have finished: it costs a minute). They are counted separately, because a change
that trades the first for the second is an improvement even when the score does
not move.

## Scope

**In.** One WhatsApp-style conversation per failed delivery, started when the NDR
arrives. Four languages: English, Hinglish, Hindi, Tamil. The four fixes the desk
actually makes: a new delivery slot, a corrected address with a pincode
serviceability check, a switch from cash to prepaid, and a confirmed refusal.
One reminder when the customer goes quiet, then a person. STOP honoured
permanently. A desk console with the full list, filters, every conversation turn
by turn, human takeover, and the metrics above.

**Out, deliberately.**

- **Payments.** Prepaid means the customer agrees to pay online and the TMS sends
  the link. We record the agreement and change the mode. We never take money.
- **Discounts, refunds, free delivery.** Refused in code, not in a prompt. The
  kick-off has the reason: someone on the desk once offered 10% off, and the
  brand billed Dellivery for it.
- **Voice.** A voice bot in five days would be worse at the one thing that
  matters, which is reading a Hindi sentence correctly.
- **Redirect to another city.** That is an address change, not a correction, and
  it changes the freight. It goes to a person.
- **Outbound calling**, per the same reasoning as voice.
- **Proving an address exists.** We check completeness, not existence: a house
  number that does not exist passes, and the desk corrects it.

## Risks, and what we did about each

| Risk | What it would cost | What is in place |
| --- | --- | --- |
| A wrong action: a write the customer did not ask for | money, and a courier penalised | The model only reads; every write is a deterministic transition behind guards, validation and a confirmation. Counted and reported separately on both evaluation sets. |
| A duplicate booking | the same as above | A key derived from the request, saved before the write, sent to the TMS, which deduplicates on it. A second identical message never reaches the write path at all. |
| The TMS accepts a write and the reply is lost | an unknown booking | Never retried. Recorded as unknown, the conversation goes to a person, and the key is kept so a human retry is safe. |
| The model misreads a customer | a wasted turn, or a handoff | One clarifying question, then a person. A model-chosen opt-out the STOP guard does not corroborate goes to a person rather than writing. |
| Customer phone numbers or addresses in a third-party AI log | legal exposure | Numbers and emails are masked before any text leaves the process; address turns are parsed locally and never sent to a model. |
| A STOP we miss | legal exposure | The STOP guard runs before the model, and the suppression list is checked before a conversation starts, so it survives a restart. |
| A thin demo | a judge sees nothing | The deployed store is deliberately not seeded, and the dashboard says so. The evidence is the two evaluation sets, not the demo's row count. |

## Where this leaves the pilot

Two evaluation sets: 300 labelled pilot conversations, and 50 written
independently by a model that never saw our failures. On the second, the machinery
alone scores 78% and with the model reading it scores 92%, with zero wrong actions
on either. The gap between those two numbers is the honest part: we have been
reading the first set, so its score flatters us, and the second is the one to plan
against.

With four weeks: per-brand policy as configuration rather than code, so a second
client is a data change; and cost per rescue instrumented properly, because that
is the number finance asks for before approving anything larger.
