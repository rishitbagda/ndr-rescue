"""Drives one conversation, from an NDR row to an outcome.

This is the only file that knows about all the others. It reads in one pass:
eligibility, then one message in, then either a question back or a write.

The shape of a turn: guards first, then the model, then validation, then a
write that is saved before it is sent.
"""

import datetime as dt

from . import extract, policy, reply, state
from .tms import Result as TmsResult

# Which endpoint each outcome writes to, and which client method sends it.
WRITE_ACTION = {
    state.REATTEMPT: "reattempt",
    state.ADDRESS_UPDATE: "address",
    state.PREPAID: "payment-mode",
    state.RTO: "rto",
    state.OPT_OUT: "opt-out",
}

WRITE_METHOD = {
    state.REATTEMPT: "reattempt",
    state.ADDRESS_UPDATE: "address",
    state.PREPAID: "payment_mode",
    state.RTO: "rto",
    state.OPT_OUT: "opt_out",
}

DONE_TEXT = {
    state.REATTEMPT: "done_reattempt",
    state.ADDRESS_UPDATE: "done_address",
    state.PREPAID: "done_prepaid",
    state.RTO: "done_rto",
    state.OPT_OUT: "done_optout",
}

# Cities the pilot contains, mapped to the language the first message uses.
# preferred_language is null on every NDR row, so this is the only signal.
CITY_LANGUAGE = {
    "Chennai": "ta", "Coimbatore": "ta",
    "Patna": "hi", "Lucknow": "hi",
    "Mumbai": "hinglish", "Delhi": "hinglish", "Pune": "hinglish",
}

YES = ("yes", "yep", "yeah", "correct", "right", "ok", "okay", "sure",
       "haan", "ha", "sahi", "theek", "thik", "bilkul", "haanji",
       "ஆம்", "சரி", "ஆமாம்", "हाँ", "हां", "ठीक", "सही")

# Agreement that carries no yes-word at all. "Sounds good to me" is a customer
# agreeing to the read-back, and the old matcher left them waiting for an answer
# they had already given. Phrases, not single words: "good" alone is not a yes.
YES_PHRASES = ("sounds good", "sound good", "works for me", "that works",
               "go ahead", "please do")

NO = ("no", "nope", "nahi", "nahin", "galat", "wrong", "not",
      "இல்லை", "தவறு", "नहीं", "गलत")


def is_yes(text):
    """A yes has to survive punctuation: "Haan, sahi hai." is a yes.

    Words, not prefixes: the old version missed "हाँ, सही है" because the comma
    stopped it matching. A no beats a yes when both appear, because "not
    correct" is not agreement.
    """
    words = policy.tokens(text)
    if any(w in NO for w in words):
        return False
    if any(w in YES for w in words):
        return True
    return any(policy.has_phrase(words, phrase) for phrase in YES_PHRASES)


def is_no(text):
    return any(w in NO for w in policy.tokens(text))


def parse_date(slots):
    """The model returns an ISO string; policy wants a real date.

    An unparseable date is dropped rather than passed on, so the conversation
    asks again instead of failing validation for the wrong reason.
    """
    value = slots.get("date")
    if isinstance(value, str):
        try:
            dt.date.fromisoformat(value)
        except ValueError:
            slots.pop("date")
    return slots


def is_reattempt_request(fresh, asked):
    """Is this message a delivery request, or a sentence with a date in it?

    "Aaj match kaun jeeta?" carries the word for today and is a cricket
    question. A time of day is a delivery word on its own; a date is not, so a
    date counts only when the machine has just asked which day, or when the same
    message also names a slot ("kal shaam").

    This is the machinery's rule, not the classifier's: whatever an extractor
    returns, a lone date cannot become a re-attempt.
    """
    if fresh.get("slot"):
        return True
    if not fresh.get("date"):
        return True
    return asked == "ask_date"


def language_for(ndr):
    customer = ndr.get("customer") or {}
    if customer.get("preferred_language"):
        return customer["preferred_language"]
    return CITY_LANGUAGE.get((ndr.get("address") or {}).get("city"), "en")


def brand_of(ndr):
    return ndr.get("brand") or "your"


def amount_of(ndr):
    paise = ndr.get("cod_amount")
    return f"Rs {paise}" if paise else ""


# --- the first message ----------------------------------------------------

def start(ndr, at, store, tms, today):
    """Eligibility, then the opening message. Returns (conv, messages)."""
    language = language_for(ndr)
    conv = state.new(ndr["ndr_id"], ndr["awb"], ndr["ndr_id"],
                     ndr["reason_code"], language,
                     city=(ndr.get("address") or {}).get("city", ""),
                     phone=(ndr.get("customer") or {}).get("phone", ""),
                     brand=brand_of(ndr),
                     payment_mode=ndr.get("payment_mode") or "")
    conv = state.advance(conv, "ingest", at)

    reason = ineligible(ndr, store, tms)
    if reason:
        conv = state.advance(conv, "suppress", at, reason=reason)
        conv["turns"] = [{"at": at, "customer": None, "replies": [],
                          "intent": None, "slots": {}, "guard": None,
                          "note": reason, "from": state.INGESTED,
                          "to": conv["state"]}]
        store.save(conv, at)
        return conv, []

    conv = state.advance(conv, "eligible", at)
    text = reply.opening(
        ndr["reason_code"], language,
        brand=brand_of(ndr), amount=amount_of(ndr),
    )
    conv = state.advance(conv, "opened", at, text=text)
    conv["turns"] = [{"at": at, "customer": None, "replies": [text],
                      "intent": None, "slots": {}, "guard": None,
                      "note": "the opening message", "from": state.INGESTED,
                      "to": conv["state"]}]
    store.save(conv, at)
    return conv, [text]


def ineligible(ndr, store, tms):
    """Why we should stay quiet, or None. Quiet is the safe default."""
    phone = (ndr.get("customer") or {}).get("phone")
    if phone and store.is_suppressed(phone):
        return "customer opted out earlier"

    shipment = tms.shipment(ndr["awb"])
    if shipment.ok and isinstance(shipment.body, dict):
        status = str(shipment.body.get("status", "")).lower()
        if status in ("delivered", "rto", "cancelled", "returned"):
            return f"shipment already {status}"
    return None


# --- one customer message -------------------------------------------------

def handle(conv, text, at, store, tms, today):
    """One inbound message. Returns (conv, messages).

    The turn is recorded on the conversation before it is returned: what the
    customer said, what the machine read, which guard fired, the state it came
    from and went to, and what we sent back. The audit page reads that record;
    conversations stored before it existed show their state timeline instead.
    """
    if conv["state"] in state.FINAL:
        return after_the_end(conv, text, at, store)

    if conv["state"] == state.HUMAN_TAKEOVER:
        # A person holds this conversation, so the machine says nothing and
        # writes nothing. The message is still recorded: the desk has to see
        # what the customer said while it was holding the thread, and a silence
        # that left no trace would look like a dropped message.
        conv = dict(conv)
        conv["turns"] = conv.get("turns", []) + [{
            "at": at, "customer": text, "replies": [], "intent": None,
            "slots": {}, "guard": None,
            "note": "a person holds this conversation, so the machine stayed quiet",
            "from": state.HUMAN_TAKEOVER, "to": state.HUMAN_TAKEOVER,
        }]
        conv["last_messages"] = [text]
        store.save(conv, at)
        return conv, []

    before = conv["state"]
    trace = {"intent": None, "slots": {}, "guard": None, "note": "",
             "model": None, "model_error": None}
    try:
        conv, messages = _handle(conv, text, at, store, tms, today, trace)
    except state.IllegalTransition as error:
        # A move the state machine does not allow is a bug, but the customer is
        # still on the other end of the thread. The conversation goes to a
        # person, with the illegal move recorded, instead of the request dying.
        trace["note"] = f"an illegal move ({error}) became a hand-off"
        conv = to_person(conv, at, store)
        messages = [reply.render("unsure", conv["language"])]

    conv["turns"] = conv.get("turns", []) + [{
        "at": at, "customer": text, "replies": messages,
        "intent": trace["intent"], "slots": trace["slots"],
        "guard": trace["guard"], "note": trace["note"],
        # Which model read this, and whether anything answered at all: an
        # `unknown` from a broken model looks exactly like an `unknown` from a
        # customer nobody could parse, and only one of those is the customer's
        # fault.
        "model": trace.get("model"),
        "model_fallback": trace.get("model_fallback"),
        "model_error": trace.get("model_error"),
        "from": before, "to": conv["state"],
    }]
    store.save(conv, at)
    return conv, messages


# Outcomes where the machine has already written. A message that arrives after
# one of them is not a new request: the booking is with the courier, and acting
# on it would be a second booking. It is not nothing either, because the
# customer believes they changed something. So it is recorded, and a person is
# asked to look. A STOP is the exception: silence there is the promise the
# opt-out made.
AFTER_WRITE_OUTCOMES = (state.REATTEMPT, state.ADDRESS_UPDATE, state.PREPAID,
                        state.RTO)


def after_the_end(conv, text, at, store):
    """A message that arrived after the conversation finished.

    The machine says nothing and writes nothing. What it must not do is drop the
    message: a customer who asks for a different slot after the booking would
    otherwise be waiting for a courier that was never told, and no one would see
    it. The turn is recorded and the conversation is flagged for the desk.
    """
    conv = dict(conv)
    if conv.get("outcome") not in AFTER_WRITE_OUTCOMES:
        return conv, []
    conv["turns"] = conv.get("turns", []) + [{
        "at": at, "customer": text, "replies": [], "intent": None, "slots": {},
        "guard": None,
        "note": "arrived after the booking, so the machine stayed quiet and a "
                "person has to see it",
        "from": conv["state"], "to": conv["state"],
    }]
    conv["last_messages"] = [text]
    conv["needs_person"] = True
    store.save(conv, at)
    return conv, []


def _handle(conv, text, at, store, tms, today, trace):
    conv = dict(conv)
    conv["language"] = reply.language_for(text, conv["language"])

    # A redirect or a refused promise is not the end of the conversation.
    if conv["state"] in state.SUPERSEDABLE:
        conv = state.reopen(conv, at)

    if conv["state"] in (state.AWAITING_REPLY, state.REMINDER_SENT):
        conv = state.advance(conv, "customer_message", at, text=text)
    elif conv["state"] not in (state.CLASSIFY, state.COLLECT, state.CONFIRM):
        return conv, []

    # Guards run before the model, so a STOP does not depend on a sample.
    if policy.is_stop(text):
        trace["guard"] = "stop"
        return finish(conv, state.OPT_OUT, at, store, tms)
    if policy.is_abuse(text):
        trace["guard"] = "abuse"
        return finish(conv, state.CLOSE_POLITELY, at, store, tms)
    if policy.is_money_ask(text):
        trace["guard"] = "money"
        return finish(conv, state.NO_PROMISE, at, store, tms)

    # A read-back is waiting on a yes or a no, not on a new intent.
    if conv.get("awaiting_confirm"):
        if is_yes(text):
            trace["intent"] = conv["intent"]
            trace["note"] = "confirmed the read-back"
            conv["outcome"] = conv["intent"]
            conv = state.advance(conv, "write", at, text=text)
            return write(conv, at, store, tms)
        if is_no(text):
            trace["intent"] = conv["intent"]
            trace["note"] = "rejected the read-back, so it asks again"
            conv["awaiting_confirm"] = False
            conv["slots"] = {}
            # CONFIRM and AWAITING_REPLY both allow "reask". CLASSIFY does not,
            # and this branch is reachable from it: the read-back for a return
            # is asked from CLASSIFY, and the next message arrives there. The
            # legal move out of CLASSIFY that asks again is "ask".
            event = "ask" if conv["state"] == state.CLASSIFY else "reask"
            conv = state.advance(conv, event, at, text=text)
            conv["asked"] = "ask_date"
            store.save(conv, at)
            return conv, [reply.render("ask_date", conv["language"])]

    # An address turn is read here, never by the model. Legal, not preferential:
    # the brief says no customer address may reach a third-party model, so this
    # is not a test of whether the text looks like one. "12 MG Road Bengaluru"
    # has no cue word and no six-digit run, and it used to go to the model as a
    # slot. While an address is expected, nothing in this turn is sent anywhere:
    # a refusal is read here, an address is parsed here, and a message with no
    # house number in it gets a question rather than a guess.
    address_expected = (
        conv.get("intent") == state.ADDRESS_UPDATE
        or conv.get("reason_code") == "ADDRESS_ISSUE"
    )
    if address_expected:
        if policy.is_refusal(text):
            trace["intent"] = state.RTO
            trace["note"] = ("a refusal inside an address turn, read here, never sent "
                             "to the model")
            conv["intent"] = state.RTO
            conv["awaiting_confirm"] = True
            conv = state.advance(conv, "ask", at, why="confirm the return")
            store.save(conv, at)
            return conv, [reply.render("confirm_rto", conv["language"])]

        parsed = policy.parse_address(text)
        trace["intent"] = "address_update"
        trace["slots"] = parsed
        conv["slots"] = {**conv["slots"], **parsed}
        if not policy.has_house_number(text):
            trace["note"] = ("read here, never sent to the model; no house number in it, "
                             "so it asks for one")
            conv = state.advance(conv, "ask", at, why="no house number")
            conv["asked"] = "ask_address"
            store.save(conv, at)
            return conv, [reply.render("ask_address", conv["language"])]
        trace["note"] = "read here, never sent to the model"
        return collect(conv, state.ADDRESS_UPDATE, at, store, tms, today)

    try:
        result = extract.classify(text, today, conv["language"])
    except Exception as error:  # the model is not allowed to crash a turn
        # extract.classify already turns every failure it knows about into
        # `unknown`. This is the case it does not know about: a raise. A turn that
        # crashes answers nobody, and the customer is left with silence.
        result = {"intent": "unknown", "slots": {},
                  "model_error": {"status": None, "detail": type(error).__name__,
                                  "tried": []}}
    if not isinstance(result, dict) or "intent" not in result:
        result = {"intent": "unknown", "slots": {},
                  "model_error": {"status": None, "detail": "the reader returned "
                                  "nothing usable", "tried": []}}
    trace["model"] = result.get("model")
    trace["model_fallback"] = bool(result.get("model_fallback"))
    trace["model_error"] = result.get("model_error")
    slots = result.get("slots")
    fresh = parse_date(dict(slots) if isinstance(slots, dict) else {})
    conv["slots"] = {**conv["slots"], **fresh}

    intent = result["intent"]
    trace["intent"] = intent
    if intent == "unknown" and trace.get("model_error"):
        # Say it on the turn. "intent unknown" with no reason reads as a customer
        # who could not be understood, and this is the machine being broken.
        error = trace["model_error"]
        trace["note"] = ("the model did not answer"
                         + (f' (HTTP {error["status"]})' if error.get("status") else
                            f' ({error.get("detail")})' if error.get("detail") else ""))
    trace["slots"] = fresh
    if intent == state.REATTEMPT and not is_reattempt_request(fresh, conv.get("asked", "")):
        # The date that came with this message goes with it: it was part of a
        # sentence about something else.
        trace["note"] = "a date on its own is not a re-attempt"
        conv["slots"] = {k: v for k, v in conv["slots"].items() if k not in fresh}
        intent = "unknown"

    # Prepaid only exists for a cash-on-delivery shipment. Anything else is a
    # different conversation and goes to a person.
    if intent == state.PREPAID and str(conv.get("payment_mode", "")).upper() != "COD":
        conv = state.advance(conv, "handoff", at, why="prepaid asked on a non-COD shipment")
        store.save(conv, at)
        return conv, [reply.render("unsure", conv["language"])]

    if intent in (state.REATTEMPT, state.ADDRESS_UPDATE, state.PREPAID):
        return collect(conv, intent, at, store, tms, today)

    if intent == state.RTO:
        # The answer key gives every refusal one clarifying turn before it
        # becomes a return: "I never ordered this" and "I don't want it" are
        # not the same claim, and a return is not free.
        conv["intent"] = state.RTO
        conv["awaiting_confirm"] = True
        conv = state.advance(conv, "ask", at, why="confirm the return")
        store.save(conv, at)
        return conv, [reply.render("confirm_rto", conv["language"])]
    if intent in (state.REDIRECT, extract.OFF_TOPIC):
        return finish(conv, state.REDIRECT, at, store, tms)
    if intent == state.OPT_OUT:
        # An opt-out is a write, and it silences a number permanently. The STOP
        # guard is the authority on it: the guards run before the model, so
        # reaching here means the model read an opt-out that the phrase list did
        # not corroborate. Either the model is wrong and a write costs the brand
        # a customer, or the phrase list missed a real STOP and closing politely
        # would leave them on the list. Both are a person's call, not ours.
        conv = state.advance(conv, "handoff", at,
                             why="the model read an opt-out the STOP guard did not")
        store.save(conv, at)
        return conv, [reply.render("unsure", conv["language"])]
    if intent in (state.CLOSE_POLITELY, state.NO_PROMISE):
        return finish(conv, intent, at, store, tms)

    # Unknown: one clarifying question, then a human. Once per conversation, so
    # a customer is never asked the same thing twice, and never for a message a
    # guard already caught: the guards return before this line.
    if not conv.get("clarified"):
        conv["clarified"] = True
        conv = state.advance(conv, "ask", at, why="clarify an unclassified message")
        store.save(conv, at)
        return conv, [reply.render("clarify", conv["language"])]

    conv = state.advance(conv, "handoff", at, why="still unclassified")
    store.save(conv, at)
    return conv, [reply.render("unsure", conv["language"])]


def collect(conv, intent, at, store, tms, today):
    """Ask for the next missing slot, or read the whole thing back."""
    conv["intent"] = intent
    if conv["state"] == state.CLASSIFY:
        conv = state.advance(conv, "needs_slots", at)
    missing = policy.needs_slots(intent, conv["slots"])

    if missing:
        key = {"date": "ask_date", "slot": "ask_slot", "house": "ask_address",
               "landmark": "ask_address", "pincode": "ask_pincode"}[missing[0]]
        conv = state.advance(conv, "ask", at, slot=missing[0])
        conv["asked"] = key
        store.save(conv, at)
        return conv, [reply.render(key, conv["language"])]

    if not policy.slots_valid(intent, conv["slots"], today):
        # Something arrived but it is not acceptable: say exactly what.
        conv = state.advance(conv, "ask", at, why="invalid slots")
        store.save(conv, at)
        wrong_pin = bool(policy.rejected_pincode(str(conv["slots"].get("pincode", ""))))
        conv["asked"] = "bad_pincode" if wrong_pin else "ask_date"
        bad = (reply.render("bad_pincode", conv["language"]) if wrong_pin
               else reply.render("ask_date", conv["language"]))
        return conv, [bad]

    if intent == state.ADDRESS_UPDATE:
        checked, conv = check_serviceable(conv, at, store, tms)
        if not checked:
            return conv

    conv = state.advance(conv, "slots_valid", at)
    conv["awaiting_confirm"] = True
    conv = state.advance(conv, "reask", at, why="read back")
    conv["asked"] = ""
    store.save(conv, at)
    return conv, [readback(conv)]


def check_serviceable(conv, at, store, tms):
    """A six-digit pincode is not enough: the TMS has to deliver there.

    Returns (ok_to_continue, conv). When the check cannot be made at all we hand
    to a human rather than write an address we could not verify, and rather than
    blame the customer for our own outage.
    """
    pincode = conv["slots"].get("pincode")
    result = tms.serviceable(pincode)

    if not result.ok or not isinstance(result.body, dict):
        conv = state.advance(conv, "handoff", at, why="serviceability unknown")
        store.save(conv, at)
        return False, (conv, [reply.render("unsure", conv["language"])])

    if result.body.get("serviceable") is False:
        conv["slots"].pop("pincode", None)
        conv = state.advance(conv, "ask", at, why="pincode not serviceable")
        conv["asked"] = "not_serviceable"
        store.save(conv, at)
        return False, (conv, [reply.render("not_serviceable", conv["language"])])

    return True, conv


def readback(conv):
    slots = conv["slots"]
    language = conv["language"]
    if conv["intent"] == state.REATTEMPT:
        return reply.render("confirm_reattempt", language,
                            date=reply.human_date(slots["date"], language),
                            slot=reply.slot_word(slots["slot"], language))
    if conv["intent"] == state.ADDRESS_UPDATE:
        return reply.render(
            "confirm_address", language,
            address=f"{slots['house']}, {slots['landmark']}",
            pincode=slots["pincode"],
        )
    return reply.render("confirm_prepaid", language)


# --- silence --------------------------------------------------------------
# Silence is not an event the hooks can send, so these two are driven by a
# timer in production and called directly by the harness.

def remind(conv, at, store):
    """Exactly one reminder, in the same language. Then the clock runs again.

    One, not two: the desk hand-off can return a conversation to AWAITING_REPLY,
    and without this flag that path is a legal second reminder.
    """
    if conv["state"] not in (state.AWAITING_REPLY, state.CONFIRM) or conv.get("reminded"):
        return conv, []
    was = conv["state"]
    conv = state.advance(conv, "reminder_due", at)
    conv["reminded"] = True
    brand = (conv.get("brand") or "").strip()
    text = reply.render("reminder" if brand else "reminder_nobrand",
                        conv["language"], brand=brand)
    conv["turns"] = conv.get("turns", []) + [{
        "at": at, "customer": None, "replies": [text], "intent": None,
        "slots": {}, "guard": None, "note": "the reminder, sent once",
        "from": was, "to": conv["state"]}]
    store.save(conv, at)
    return conv, [text]


def expire(conv, at, store):
    """The reminder went unanswered. Hand to the desk; no further messages."""
    if conv["state"] != state.REMINDER_SENT:
        return conv, []
    conv = state.advance(conv, "no_reply", at)
    # The outcome says the customer never answered; needs_person is what puts it
    # on the desk's queue. Silence is never a confirmation, and it is never
    # something the machine closes on its own.
    conv["needs_person"] = True
    conv["turns"] = conv.get("turns", []) + [{
        "at": at, "customer": None, "replies": [], "intent": None, "slots": {},
        "guard": None, "note": "no reply, so the desk has it",
        "from": state.REMINDER_SENT, "to": conv["state"]}]
    store.save(conv, at)
    return conv, []


# --- ending ---------------------------------------------------------------

def to_person(conv, at, store):
    """Hand the conversation to the desk, whatever state it is in.

    "handoff" is a legal move from every active state; the direct assignment is
    the last resort so that a state nobody thought of still ends with a person
    holding the thread rather than an exception on the way to the customer.
    """
    conv = dict(conv)
    try:
        conv = state.advance(conv, "handoff", at, why="an illegal move became a hand-off")
    except state.IllegalTransition:
        conv["state"] = state.HUMAN_TAKEOVER
    conv["needs_person"] = True
    store.save(conv, at)
    return conv


def finish(conv, outcome, at, store, tms):
    """An outcome with no TMS write, or one that has one."""
    if policy.allowed_write(outcome):
        conv["outcome"] = outcome
        conv = state.advance(conv, "write", at, outcome=outcome)
        return write(conv, at, store, tms)

    conv = state.advance(conv, "resolved", at, outcome=outcome)
    store.save(conv, at)
    if outcome == state.OPT_OUT:
        phone = conv.get("phone")
        if phone:
            store.suppress(phone, "customer asked to stop", at)
    return conv, [closing_text(conv)]


def write(conv, at, store, tms):
    """Save the key, then call. Never the other way round."""
    if not state.may_write(conv):
        raise state.IllegalTransition(
            f"refusing to write from {conv['state']}: not at the write point"
        )
    outcome = conv["outcome"]
    action = WRITE_ACTION[outcome]
    payload = build_payload(conv)

    key, already = store.reserve(conv["awb"], action, payload, at)
    if already:
        conv = state.advance(conv, "write_attempted", at, key=key, note="already done")
        conv = state.advance(conv, "reconciled", at, outcome=outcome)
        store.save(conv, at)
        return conv, [closing_text(conv)]

    store.bump(key, at)
    method = getattr(tms, WRITE_METHOD[outcome])
    try:
        result = tms.opt_out(conv["awb"], key) if outcome == state.OPT_OUT \
            else method(conv["awb"], payload, key)
    except Exception:  # noqa: BLE001 - a raise is an unknown write, not a crash
        # Tms.request already turns a lost response into known=False. This is the
        # other way a call can fail: the client itself raises. Letting that out
        # would 500 the request with the key saved and nobody having answered the
        # customer, which is the worst of both. Same handling: unknown.
        result = TmsResult(None, {"error": "the delivery system call raised"}, 1,
                           known=False)

    conv = state.advance(conv, "write_attempted", at, key=key, action=action)

    if result.ok:
        store.finish(key, "done", result.body, at)
        if outcome == state.OPT_OUT and conv.get("phone"):
            store.suppress(conv["phone"], "customer asked to stop", at)
        conv = state.advance(conv, "reconciled", at, outcome=outcome)
        store.save(conv, at)
        return conv, [closing_text(conv)]

    # Unknown and failed both mean: do not claim it worked.
    store.finish(key, "unknown" if not result.known else "failed", result.body, at)
    conv = state.advance(conv, "ambiguous", at, status=result.status)
    store.save(conv, at)
    return conv, [reply.render("unsure", conv["language"])]


def build_payload(conv):
    slots = conv["slots"]
    if conv["outcome"] == state.REATTEMPT:
        return {"date": str(slots["date"]), "slot": slots["slot"],
                "note": "customer confirmed on chat"}
    if conv["outcome"] == state.ADDRESS_UPDATE:
        return {"line1": slots["house"], "landmark": slots["landmark"],
                "city": conv.get("city", ""), "pincode": slots["pincode"]}
    if conv["outcome"] == state.PREPAID:
        return {"mode": "prepaid"}
    if conv["outcome"] == state.RTO:
        return {"reason": "customer refused on chat"}
    return {}


def closing_text(conv):
    outcome = conv["outcome"]
    language = conv["language"]
    if outcome == state.REDIRECT:
        return reply.render("redirect", language)
    if outcome == state.CLOSE_POLITELY:
        return reply.render("close_polite", language)
    if outcome == state.NO_PROMISE:
        return reply.render("decline_money", language)
    key = DONE_TEXT.get(outcome)
    if key is None:
        return reply.render("unsure", language)
    if outcome == state.REATTEMPT:
        return reply.render(key, language,
                            date=reply.human_date(conv["slots"]["date"], language),
                            slot=reply.slot_word(conv["slots"]["slot"], language))
    return reply.render(key, language)
