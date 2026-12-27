# Discovery note: NDR rescue for Dellivery

For Ritu Malhotra, Head of Last-Mile Operations.

## Who is involved

**The NDR desk.** Forty people in Gurugram, led by Fatima, working a spreadsheet
of failed deliveries by phone. Every call is a person; the list outlasts the day.

**The customer.** Someone who ordered cash-on-delivery, missed a courier, and now
decides whether they still want the parcel. They write in English, Hinglish,
Hindi or Tamil, sometimes angry.

**Ritu.** Owns the RTO number the brands complain about, and needs a cost per rescue
finance will accept.

**Karan, the TMS engineer.** Owns the system we write into. Two warnings shape the
build: the API is flaky and rate-limited, and a double reschedule penalises the
courier.

**The brand.** Pays the freight both ways when a parcel comes back, and dislikes
promises of money.

## Today's process

18% of cash-on-delivery shipments fail on the first attempt. The desk works
the NDRs by phone from a spreadsheet, reaches roughly 35% of customers, often after
the courier has marked the parcel for return. Each return
costs the brand ₹150–200.

## What success means

The brief's own targets:

+---------------------------+--------------+----------------------+
| Metric                    | Today        | Target in four weeks |
+===========================+==============+======================+
| RTO rate on pilot brands  | 31%          | below 24%            |
+---------------------------+--------------+----------------------+
| Re-attempt success        | not measured | above 70%            |
+---------------------------+--------------+----------------------+
| Median time to resolve    | a phone queue | under 2 hours       |
+---------------------------+--------------+----------------------+
| Cost per rescued shipment | ₹0.35 to ₹3.38, modelled | under ₹10 |
+---------------------------+--------------+----------------------+

One of the four cannot be measured inside a pilot week: re-attempt success needs
the courier's next run. Cost per rescue is modelled rather than billed, because
there is no production run to divide: measured model spend over the share of
conversations that are rescuable, with hosting as the width of the range. The
build says which of its numbers are measured and which are modelled. The number
to watch is not accuracy but the ratio of **wrong actions** to **handoffs**.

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

## Risks

| Risk | What it would cost | What is in place |
| --------------------- | -------------------- | ------------------------------------ |
| A wrong write, or a duplicate | money, a courier penalised | The model only reads; every write is guarded and keyed, so the TMS deduplicates. |
| A write accepted, reply lost | an unknown booking | Never retried; recorded unknown, handed to a person, key kept. |
| The model misreads | a wasted turn, or a handoff | One clarifying question, then a person; a model-read opt-out never writes. |
| PII in an AI log, or a STOP we miss | legal exposure | Masked before any text leaves; the STOP guard runs first, and the list is checked. |
| A thin demo | a judge sees nothing | One click writes six synthetic demo conversations, and `/play` starts a fresh synthetic conversation a judge can reply in end to end; nothing on that path can write to the delivery system. The numbers are the two evaluation sets. |

## Where this leaves the pilot

Two evaluation sets: 300 labelled pilot conversations, and 50 written
independently by a model that never saw our failures. On the second, the machinery
alone scores 78% and with the model reading it scores 92%, with zero wrong actions
on either. The gap between those two numbers is the honest part: we have been
reading the first set, so its score flatters us, and the second is the one to plan
against.
