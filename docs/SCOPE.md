# Scope for the pilot

Written against Ritu Malhotra's brief and the kick-off call. One page, so the
client can argue with it before I build the wrong thing.

## What the brief asks for

- Reach every NDR customer within 30 minutes of the failed attempt, on chat, in
  their language.
- Fix what can be fixed: a new slot, a corrected address, paying online instead
  of cash.
- Write the outcome into the TMS so the courier app shows it on the next run.
- Let the desk see everything and take over any conversation.

## What this build does

One conversation per failed attempt. An opening message chosen by reason code,
in the customer's language, sent inside the window. The customer replies; the
system works out what they want, asks for whatever is missing, reads the whole
thing back, and only then writes to the TMS. Every conversation ends in one of
nine named outcomes, and the desk can take over from any state.

The automation target is the cheap, high-volume part: slot changes, address
corrections, prepaid switches, refusals and opt-outs. Everything ambiguous goes
to a person.

## What it does not do, and why

**No payments.** The brief says prepaid means the customer agrees to pay online.
It does not say we take the money. We record the agreement and change the
payment mode; the actual payment link is out of scope for a five-day pilot and
would be a different integration with a different failure mode.

**No discounts, refunds, free delivery, or any promise about money.** Enforced
in code, not in a prompt. If a customer asks, the answer is a refusal plus a
re-attempt or a return.

**No voice.** The brief says chat. A voice bot in five days would be worse at
the one thing that matters, which is reading a Hindi sentence correctly.

**No new address entered from scratch.** We collect house number, landmark and
pincode, and we check the pincode is serviceable. We do not let a customer
redirect a parcel to a different city, because that is an address change, not a
correction, and it changes the freight.

**No analytics product.** There is a dashboard, because the brief asks for the
four metrics and the desk needs them: contacted, resolved, rescued % and time to
resolve, with cost per rescue beside them, and a page of the pilot's events by
reason code, brand and city. What there is not is cohort charts, funnels,
retention or an export beyond the one CSV. The timeline is in the TMS and the
conversation is in our store.

## How we will know it worked

Ritu's four-week numbers are the real test: RTO down from 31% to under 24%,
re-attempt success above 70%, median time to resolve under two hours. In the
pilot week the measurable proxy is the one the evaluator scores: does the
conversation end in the outcome a human would have chosen, on all 300 labelled
cases, with the failure list attached.

## The one number to argue about

Cost per rescued shipment. A scheduled re-attempt is not a rescue until the next
attempt actually succeeds, and the sandbox cannot show a subsequent delivery, so
the dashboard's figure is a model: measured model spend divided by the share of
conversations whose label asks for a rescue, with hosting as the width of the
range. The honest label for the pilot figure is cost per confirmed intervention,
and the page says modelled rather than measured for exactly that reason.
