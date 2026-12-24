# Discovery note: NDR rescue for Dellivery

For Ritu Malhotra, Head of Last-Mile Operations, written after the brief, the
kick-off transcript and the build.

## Who is involved

**The NDR desk.** Forty people in Gurugram, led by Fatima, working a spreadsheet
of failed deliveries and calling customers one at a time. Every call is a person,
and the list is longer than the day.

**The customer.** Someone who ordered cash-on-delivery, missed a courier, and now
decides whether they still want the parcel. They write in English, Hinglish,
Hindi or Tamil, sometimes angry, sometimes about something else.

**Ritu.** Owns the RTO number the brands complain about, and needs a cost per
rescue she can defend to finance.

**Karan, the TMS engineer.** Owns the system we write into. His two warnings shape
the build: the API is flaky and rate-limited, and a double reschedule gets the
courier penalised.

**The brand.** Pays the freight both ways when a parcel comes back, and dislikes
anyone promising money on its behalf.

## Today's process

About 18% of cash-on-delivery shipments fail on the first attempt. The desk works
the resulting NDRs by phone from a spreadsheet, reaches roughly 35% of customers,
often after the courier has marked the parcel for return. Each return
costs the brand ₹150–200, and brands are leaving over the rate.

## What success means

The brief's own targets:

| Metric | Today | Target in four weeks |
| --- | --- | --- |
| RTO rate on pilot brands | 31% | below 24% |
| Re-attempt success | not measured | above 70% |
| Median time to resolve | a phone queue | under 2 hours |
| Cost per rescued shipment | not measured | under ₹10 |

Two of the four cannot be measured inside a pilot week: re-attempt success needs
the courier's next run, cost per rescue a month of spend. The build says so, and
measures what it can: outcome, handoffs, time to resolution, writes.

The number to watch is not accuracy but the ratio between **wrong
actions** (a write the customer did not ask for: it costs the brand money) and
**handoffs** (a human takes a conversation the machine could have finished: it
costs a minute).

## Scope

**In.** One WhatsApp-style conversation per failed delivery, started when the NDR
arrives, in English, Hinglish, Hindi or Tamil. The four fixes the desk makes: a
new delivery slot, a corrected address with a pincode check, cash to prepaid, a
confirmed refusal. One reminder when the customer goes quiet, then a person. STOP
honoured permanently. A desk console with the full list, filters, turn by turn,
takeover and the metrics.

**Out, deliberately.**

- **Payments.** Prepaid means the customer agrees to pay online and the TMS sends
  the link; we record the agreement and change the mode. We take no money.
- **Discounts, refunds, free delivery.** Refused in code, not in a prompt: someone
  on the desk once offered 10% off, and the brand billed Dellivery for it.
- **Voice, and outbound calling.** A voice bot in five days would be worse at the
  one thing that matters, reading a Hindi sentence.
- **Redirect to another city.** An address change, not a correction, and it
  changes the freight. A person decides.
- **Proving an address exists.** We check completeness, not existence; the desk
  corrects what fails.

## Risks, and what we did about each

| Risk | What it would cost | What is in place |
| --- | --- | --- |
| A wrong action: a write the customer did not ask for | money, and a courier penalised | The model only reads; every write is a deterministic transition behind guards, validation and a confirmation. |
| A duplicate booking | the same as above | A key derived from the request, saved before the write, sent to the TMS, which deduplicates on it. A second identical message never reaches the write path. |
| The TMS accepts a write and the reply is lost | an unknown booking | Never retried. Recorded as unknown, the conversation goes to a person, and the key is kept so a human retry is safe. |
| The model misreads a customer | a wasted turn, or a handoff | One clarifying question, then a person. A model-read opt-out the STOP guard does not corroborate goes to a person, never to a write. |
| Customer phone numbers or addresses in a third-party AI log | legal exposure | Numbers and emails are masked before any text leaves the process; address turns are parsed locally and never sent to a model. |
| A STOP we miss | legal exposure | The STOP guard runs before the model, and the suppression list is checked before a conversation starts, so it survives a restart. |
| A thin demo | a judge sees nothing | The deployed store is deliberately not seeded, and the dashboard says so. The evidence is the two evaluation sets, not the demo. |

## Where this leaves the pilot

Two evaluation sets: 300 labelled pilot conversations, and 50 written
independently by a model that never saw our failures. On the second, the machinery
alone scores 78% and with the model reading it scores 92%, with zero wrong actions
on either. The gap between those two numbers is the honest part: we have been
reading the first set, so its score flatters us, and the second is the one to plan
against.
