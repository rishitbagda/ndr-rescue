# NDR rescue: pilot handover note

**What this is.** A WhatsApp agent that picks up a failed delivery the moment the courier
marks it, talks to the customer in their own language, and writes the result back into the
delivery system. One service, deployed on a free host, with conversation state in Postgres
so a restart does not lose a thread.

**What it does.** Nine named outcomes. The desk sees every conversation and can take any of
them over, and the machine stops the moment it does. The machine answers the cheap, high-volume
categories: a new delivery slot, a corrected address, a switch from cash to prepaid, a refusal,
an opt-out, and one reminder when the customer goes quiet. A refund or a discount is answered
with a refusal, never a promise. Anything the machine cannot read with confidence goes to a
person, after one clarifying question rather than on the first unreadable message.

**The design decision worth knowing.** The model reads; the code acts. A language model turns
a customer's message into an intent and a few slots, and that is all it does. Every state
transition, every validation and every write to the delivery system is deterministic Python.
No model output can book a Sunday, accept a truncated pincode, or promise a refund. Across both
evaluation sets below, that rule held without exception: zero wrong actions.

**What it does not do, and why.** No payments: prepaid means the customer agrees to pay
online, and the delivery system sends the link, so we record the agreement and change the
mode rather than take money we were not asked to take. No discounts, refunds or free delivery,
enforced in code rather than in a prompt, because the last person who offered ten percent off
got the brand billed. No voice, because a voice bot in five days would be worse at the one
thing that matters, which is reading a Hindi sentence correctly. No redirect to a different
city: that is an address change, not a correction, and it changes the freight.

**How we know it works.** Two sets, both replayed through the real state machine, the real
guards, the real slot validation and the real write path, against a recording delivery system.

On the 300 labelled pilot conversations: 89.0% exact outcome with no model at all, which means
the machinery is doing the work and the model is not a dependency for correctness. By language:
Hinglish 95.5%, English 90.4%, Hindi 88.4%, Tamil 75.5%.

On a second set of 50 conversations, written independently from the brief and never shown to
us, the same machinery scored 72.0% as first measured, and 78.0% after the two bugs that set
surfaced were fixed. The gap is the honest part: we have been reading the first set, so 89.0%
flatters it. With the model reading the messages instead of the keyword baseline, the same 50
score 92.0% and the 300 score 100%. Neither set produced a single wrong action, in any of those
runs. Every failure in both is listed with the turns that produced it, not summarised.

**What we cannot tell you yet, and will not pretend to.** Re-attempt success needs the
courier's next run, which we do not see. The number you actually care about, RTO down from 31%,
cannot be measured inside a pilot week. The dashboard shows all four and marks the one it cannot
compute as unmeasurable, with the reason.

Cost per rescued shipment is a model rather than a bill, because there is no production run to
divide. Model spend is measured: 235 calls across the 300 conversations, the prompt and the reply
measured, the published price of the model. Divided by the conversations that are rescuable, that
is about a paisa a rescue. The range on the dashboard, thirty-five paise to three rupees
thirty-eight, is hosting and nothing else: the free plan against a paid instance, at the pilot's
volume against ten times it. Ten rupees was the number to stay under, and the model says we are.

**The risk to watch.** A wrong action costs a brand money and an unnecessary handoff costs a
minute, so they are counted separately rather than averaged into one accuracy figure. Today it
is zero wrong actions, with the rest split between handoffs and conversations waiting on a
customer. The first week on real traffic is where that ratio is actually decided.

**The first thing we would add with four weeks.** Per-brand policy as configuration rather than
code, so a second client is a data change, and the cost per rescue instrumented properly, because
that is the number finance will ask for before they approve anything larger.
