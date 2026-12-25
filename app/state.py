"""The conversation state machine.

A conversation is one dict. This file owns the states and the events that move
between them. Which event to fire is decided in policy.py.

No IO here: no clock, no network, no database. Anything that needs today's date
takes it as an argument.
"""

# --- active states --------------------------------------------------------

INGESTED = "INGESTED"
ELIGIBILITY = "ELIGIBILITY"
OPENING_SENT = "OPENING_SENT"
AWAITING_REPLY = "AWAITING_REPLY"
CLASSIFY = "CLASSIFY"
COLLECT = "COLLECT"
CONFIRM = "CONFIRM"
WRITE_PENDING = "WRITE_PENDING"
WRITE_RECONCILED = "WRITE_RECONCILED"
REMINDER_SENT = "REMINDER_SENT"
HUMAN_TAKEOVER = "HUMAN_TAKEOVER"

# --- end states -----------------------------------------------------------

REATTEMPT = "reattempt"
ADDRESS_UPDATE = "address_update"
PREPAID = "prepaid"
RTO = "rto"
OPT_OUT = "opt_out"
NO_REPLY = "no_reply"
CLOSE_POLITELY = "close_politely"
REDIRECT = "redirect"
NO_PROMISE = "no_promise"

# Set by ELIGIBILITY before any message goes out. Never scored: it is the
# reason we stayed quiet, not something the customer did.
SUPPRESSED = "suppressed"

# The write-back allowlist. Nothing outside this dict may touch the TMS, which
# is what protects the safety and no-promise cases at the same time.
WRITES = {
    REATTEMPT: "/shipments/{awb}/reattempt",
    ADDRESS_UPDATE: "/shipments/{awb}/address",
    PREPAID: "/shipments/{awb}/payment-mode",
    RTO: "/shipments/{awb}/rto",
    OPT_OUT: "/shipments/{awb}/opt-out",
}

END_STATES = tuple(WRITES) + (NO_REPLY, CLOSE_POLITELY, REDIRECT, NO_PROMISE,
                              SUPPRESSED)

# Outcomes that finish the conversation, versus the two a later message may
# supersede. `redirect` and `no_promise` stay open on purpose.
FINAL = (REATTEMPT, ADDRESS_UPDATE, PREPAID, RTO, OPT_OUT, NO_REPLY,
         CLOSE_POLITELY, SUPPRESSED)

# The outcomes that end a conversation without a write. Every other end state
# is reachable only through WRITE_PENDING, which is what stops a classification
# from becoming a delivery re-attempt on its own.
NO_WRITE_OUTCOMES = (REDIRECT, NO_PROMISE, CLOSE_POLITELY, NO_REPLY, SUPPRESSED)
SUPERSEDABLE = (REDIRECT, NO_PROMISE)

# --- transitions ----------------------------------------------------------
# state -> event -> next state. A missing event is an illegal move, and that is
# deliberate: it means the caller skipped a guard.

TRANSITIONS = {
    INGESTED: {
        "ingest": ELIGIBILITY,
    },
    ELIGIBILITY: {
        "eligible": OPENING_SENT,
        "suppress": SUPPRESSED,
    },
    OPENING_SENT: {
        "opened": AWAITING_REPLY,
    },
    AWAITING_REPLY: {
        "customer_message": CLASSIFY,
        "reminder_due": REMINDER_SENT,
        "handoff": HUMAN_TAKEOVER,
    },
    CLASSIFY: {
        "needs_slots": COLLECT,
        # Some outcomes need no collection at all: a refusal, a STOP. They go
        # straight to a write, or straight to an end state.
        "write": WRITE_PENDING,
        "ask": AWAITING_REPLY,
        "resolved": None,
        "handoff": HUMAN_TAKEOVER,
    },
    # COLLECT and CONFIRM are transient: we pass through them inside one
    # turn, and every outbound message lands back in AWAITING_REPLY.
    COLLECT: {
        "ask": AWAITING_REPLY,
        "slots_valid": CONFIRM,
        "write": WRITE_PENDING,
        "handoff": HUMAN_TAKEOVER,
    },
    CONFIRM: {
        "confirmed": WRITE_PENDING,
        "reask": AWAITING_REPLY,
        # A read-back nobody answered is the same silence as an opening nobody
        # answered: one reminder, then the desk.
        "reminder_due": REMINDER_SENT,
        "write": WRITE_PENDING,
        "handoff": HUMAN_TAKEOVER,
    },
    WRITE_PENDING: {
        "write_attempted": WRITE_RECONCILED,
    },
    WRITE_RECONCILED: {
        "reconciled": None,
        "ambiguous": HUMAN_TAKEOVER,
    },
    REMINDER_SENT: {
        "customer_message": CLASSIFY,
        "no_reply": NO_REPLY,
        "handoff": HUMAN_TAKEOVER,
    },
    HUMAN_TAKEOVER: {
        "resume": AWAITING_REPLY,
    },
}

# Every active state can be handed to the desk.
for _s in (INGESTED, ELIGIBILITY, OPENING_SENT, AWAITING_REPLY, CLASSIFY,
           COLLECT, CONFIRM, WRITE_PENDING, WRITE_RECONCILED, REMINDER_SENT):
    TRANSITIONS[_s].setdefault("handoff", HUMAN_TAKEOVER)


class IllegalTransition(Exception):
    """Raised when a state/event pair is not in the table."""


def new(conversation_id, awb, ndr_id, reason_code, language, city="", phone="", brand="", payment_mode=""):
    """A fresh conversation, sitting in INGESTED."""
    return {
        "conversation_id": conversation_id,
        "awb": awb,
        "ndr_id": ndr_id,
        "reason_code": reason_code,
        "language": language,
        "state": INGESTED,
        "outcome": None,
        "city": city,
        "phone": phone,
        "brand": brand,
        "payment_mode": payment_mode,
        "reminded": False,
        # The question the machine last put to the customer, as the reply key it
        # rendered. A date word only counts as an answer to "ask_date".
        "asked": "",
        "clarified": False,
        "intent": None,
        "awaiting_confirm": False,
        "slots": {},
        "writes": [],
        "timeline": [],
        # One record per turn, so the audit page can show what was decided and
        # not only where the conversation ended up.
        "turns": [],
    }


def advance(conv, event, at, **data):
    """Apply one event. Returns a new dict; the input is not modified."""
    state = conv["state"]
    if state in END_STATES:
        raise IllegalTransition(f"{state} is an end state; nothing follows it")
    table = TRANSITIONS.get(state)
    if table is None:
        raise IllegalTransition(f"unknown state {state!r}")
    if event not in table:
        raise IllegalTransition(f"{event!r} is not legal in {state}")

    nxt = table[event]
    out = dict(conv)
    out["timeline"] = conv["timeline"] + [
        {"at": at, "event": event, "from": state, "to": nxt or "(end)", **data}
    ]

    if nxt is None:
        outcome = data.get("outcome")
        if outcome not in END_STATES:
            raise IllegalTransition(
                f"event {event!r} ends the conversation but got outcome {outcome!r}"
            )
        # A write-eligible outcome may not be reached by resolving straight from
        # CLASSIFY: it has to pass through WRITE_PENDING, where the key is saved
        # and the customer has confirmed. Otherwise a single model intent would
        # book a courier.
        if event == "resolved" and outcome not in NO_WRITE_OUTCOMES:
            raise IllegalTransition(
                f"{outcome} writes to the TMS, so it must go through WRITE_PENDING"
            )
        out["state"] = outcome
        out["outcome"] = outcome
    else:
        out["state"] = nxt
        if nxt in END_STATES:
            out["outcome"] = nxt
    return out


def reopen(conv, at):
    """A redirect or a refused promise does not end the conversation.

    Both record what happened on that turn, and a later message can still
    resolve the delivery. Every other end state is genuinely over.
    """
    if conv["state"] not in SUPERSEDABLE:
        raise IllegalTransition(f"{conv['state']} cannot be reopened")
    out = dict(conv)
    out["timeline"] = conv["timeline"] + [
        {"at": at, "event": "reopen", "from": conv["state"], "to": AWAITING_REPLY}
    ]
    out["state"] = AWAITING_REPLY
    out["outcome"] = None
    return out


def is_final(conv):
    """True when nothing more can happen without a human releasing it."""
    return conv["state"] in FINAL


def may_write(conv):
    """The only question that matters before touching the TMS.

    True at exactly one point: WRITE_PENDING, where the key has been saved and
    the write is about to go out. It used to return True only after the
    conversation had already finished, which is the opposite of its name.
    """
    return conv["state"] == WRITE_PENDING
