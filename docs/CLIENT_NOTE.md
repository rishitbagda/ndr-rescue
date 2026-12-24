# NDR rescue: pilot handover note

**What this is.** A WhatsApp agent that picks up a failed delivery the moment the courier
marks it, talks to the customer in their own language, and writes the result back into the
delivery system. One service, deployed on a free host, with conversation state in Postgres
so a restart does not lose a thread.

**What it does.** Nine named outcomes, and the desk can see every conversation and take over
any of them. The machine answers the cheap, high-volume categories: a new delivery slot, a
corrected address, a switch from cash to prepaid, a refusal, an opt-out, and one reminder when
the customer goes quiet. Everything expensive goes to a person: a delivered-but-denied claim,
a wrong item, a refund status, or anything the machine cannot read with confidence.

**The design decision worth knowing.** The model reads; the code acts. A language model turns
a customer's message into an intent and a few slots, and that is all it does. Every state
transition, every validation and every write to the delivery system is deterministic Python.
No model output can book a Sunday, accept a truncated pincode, or promise a refund. On the
300 pilot conversations that rule held without exception: zero wrong actions.

**What it does not do, and why.** No payments: prepaid means the customer agrees to pay
online, and the delivery system sends the link, so we record the agreement and change the
mode rather than take money we were not asked to take. No discounts, refunds or free delivery,
enforced in code rather than in a prompt, because the last person who offered ten percent off
got the brand billed. No voice, because a voice bot in five days would be worse at the one
thing that matters, which is reading a Hindi sentence correctly. No redirect to a different
city: that is an address change, not a correction, and it changes the freight.

**How we know it works.** The 300 labelled pilot conversations are replayed through the real
state machine, the real guards, the real slot validation and the real write path, against a
recording delivery system. Exact outcome accuracy is 89.0% with no model at all, which means
the machinery is doing the work and the model is not a dependency for correctness. By language:
Hinglish 95.5%, English 90.4%, Hindi 88.4%, Tamil 75.5%. Every failure is listed with the turns
that produced it, not summarised.

**What we cannot tell you yet, and will not pretend to.** Re-attempt success needs the
courier's next run, which we do not see. Cost per rescued shipment needs a month of model and
hosting spend. The number you actually care about, RTO down from 31%, cannot be measured inside
a pilot week. The dashboard shows all four and marks the two it cannot compute as unmeasurable,
with the reason.

**The risk to watch.** A wrong action costs a brand money and an unnecessary handoff costs a
minute, so they are counted separately rather than averaged into one accuracy figure. Today it
is zero wrong actions and 21 handoffs on 300 conversations. The first week on real traffic is
where that ratio is actually decided.

**The first thing we would add with four weeks.** Per-brand policy as configuration rather than
code, so a second client is a data change, and the cost per rescue instrumented properly, because
that is the number finance will ask for before they approve anything larger.
