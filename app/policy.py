"""Deterministic rules.

Every function here takes text or plain values and returns a decision. No IO, no
clock, no model. These are the rules that must be right every single time, so
they are code rather than a prompt: the STOP case, the abuse case, the
five-digit pincode and the Sunday are all scored.

The model's job is to read a sentence. This file's job is to decide what is
allowed. Nothing the model says can widen what this file permits.
"""

import datetime as dt
import re

from . import state

# Words, not substrings. A substring match on "bc" closes the conversation on
# "Flat 302, ABC Towers", and on "McDonalds", and on "Kothanur". Every guard
# below works on whole words for that reason.
_WORD = re.compile(r"[^\W_]+", re.UNICODE)

# --- the pre-model guards -------------------------------------------------
# These run on the raw message before any model sees it, so the decision
# cannot drift with sampling temperature.

_STOP_EXACT = {
    "stop", "unsubscribe", "opt out", "optout", "opt-out",
    "band karo", "mat bhejo", "niruthu", "niruthunga",
}

# Phrases that are an unsubscribe wherever they appear in the sentence.
_STOP_PHRASE = (
    "stop", "unsubscribe", "stop sending", "stop messaging",
    "don't message", "dont message", "do not message",
    "mat bhejo", "message band", "msg band", "bhejna band",
    "never contact", "do not contact", "don't contact", "dont contact",
    "mujhe message mat", "no more messages", "stop messaging me",
    "மீண்டும் தொடர்பு", "संपर्क मत",
)

_ABUSE = (
    "fuck", "fucking", "shit", "bitch", "asshole", "bastard",
    "chutiya", "chutiy", "bhosdi", "bhosdike", "madarchod", "gandu",
    "behenchod", "bhenchod", "bc", "mc", "harami", "kutte",
    "thevdiya", "otha", "punda",
    # The pilot's abuse cases are scripted, not profane: "you people are
    # useless", "don't trouble me". Matched as phrases so a real complaint
    # about a late delivery is not mistaken for abuse.
    "useless", "idiot", "go to hell", "bekaar ho", "बेकार हो", "पागल हो", "pagal ho",
    "परेशान मत करो", "pareshan mat karo", "dimaag mat khao",
    "பயனற்றவர்கள்", "தொல்லை செய்யாதீர்கள்",
)

_MONEY = (
    "discount", "refund", "waiver", "free delivery", "free mein",
    "free me", "paisa wapas", "paise wapas", "refund karo",
    "kam karo", "price kam", "rate kam", "chhoot", "chhut",
    "extra charge", "cancel karke paisa", "money back",
    "छूट", "தள்ளுபடி", "waive", "waiver", "रिफंड", "पैसे वापस",
    "पैसा वापस", "पணம் திரும்ப",
)


def _norm(text):
    return " ".join(text.lower().strip().split())


def tokens(text):
    """The words in a message. Devanagari and Tamil come through whole."""
    return _WORD.findall(text.lower())


def has_phrase(words, phrase):
    """True when every word of the phrase appears consecutively in the message."""
    want = _WORD.findall(phrase.lower())
    if not want:
        return False
    n = len(want)
    if n == 1:
        return want[0] in words
    return any(words[i:i + n] == want for i in range(len(words) - n + 1))


# Words that can sit around an unsubscribe without changing it: "please stop",
# "mujhe mat bhejo".
_STOP_FILLER = {
    "please", "pls", "kindly", "just", "now", "me", "us", "to", "the", "a",
    "sending", "send", "message", "messages", "msg", "msgs", "any", "more",
    "mujhe", "hame", "hum", "ko", "ab", "se", "aur", "karo", "kar", "do",
    "dena", "band", "bhejo", "bhejna", "mat", "na", "not", "no", "stop",
    "again", "ever", "contact", "messaging", "sending",
}


def is_stop(text):
    """STOP, or an unambiguous unsubscribe.

    Whole words, and the phrase has to be essentially the whole message. Two
    traps sit in the answer key and both are tested:

    'Stop wasting my time' is close_politely, not an opt-out.
    'aaj mat bhejo, kal bhejo' means send it tomorrow, and matching 'mat bhejo'
    inside it would permanently silence a customer who asked to be rebooked.
    """
    words = tokens(text)
    if not words:
        return False

    phrase = None
    for candidate in _STOP_PHRASE:
        if has_phrase(words, candidate):
            phrase = candidate
            break
    if phrase is None:
        return False

    leftover = [w for w in words if w not in _WORD.findall(phrase.lower())]
    return all(w in _STOP_FILLER for w in leftover)


def is_abuse(text):
    words = tokens(text)
    return any(has_phrase(words, w) for w in _ABUSE)


def is_money_ask(text):
    """A discount, refund, waiver or free delivery. We never promise money.

    Whole words again: 'chhutti' (a holiday) is not 'chhut' (a discount).
    """
    words = tokens(text)
    return any(has_phrase(words, w) for w in _MONEY)


# --- pincode --------------------------------------------------------------

def pincodes(text):
    """Standalone 5- or 6-digit numbers in the message.

    A 5-digit pincode is the truncated case the answer key scores, so the
    caller needs to see it rather than silently drop it.
    """
    found = []
    digits = ""
    for ch in text + " ":
        if ch.isdigit():
            digits += ch
        else:
            if len(digits) in (5, 6):
                found.append(digits)
            digits = ""
    return found


def valid_pincode(pin):
    """Six digits. Serviceability is checked by the TMS, not here."""
    return isinstance(pin, str) and len(pin) == 6 and pin.isdigit()


def rejected_pincode(text):
    """A 5-digit pincode in the message, if the customer sent one."""
    for p in pincodes(text):
        if len(p) == 5:
            return p
    return None


# --- dates and slots ------------------------------------------------------

SLOTS = ("morning", "afternoon", "evening")

_HORIZON_DAYS = 3  # today, +1, +2, +3


def valid_date(d, today):
    """Within today..today+3, and not a Sunday.

    Accepts an ISO string or a date, because the slot arrives as JSON.
    """
    if isinstance(d, str):
        try:
            d = dt.date.fromisoformat(d)
        except ValueError:
            return False
    if d is None:
        return False
    delta = (d - today).days
    return 0 <= delta <= _HORIZON_DAYS and d.weekday() != 6


def valid_slot(slot):
    return slot in SLOTS


# --- what the TMS may be told --------------------------------------------

def allowed_write(outcome):
    """The allowlist. Five outcomes, nothing else."""
    return outcome in state.WRITES


# --- intent -> outcome ----------------------------------------------------
# Returns an end state, or None when the conversation is not there yet.

def needs_slots(intent, slots):
    """Which slots the intent still requires before it can be confirmed."""
    if intent == state.REATTEMPT:
        return [s for s in ("date", "slot") if not slots.get(s)]
    if intent == state.ADDRESS_UPDATE:
        return [s for s in ("house", "landmark", "pincode") if not slots.get(s)]
    return []


def slots_valid(intent, slots, today):
    """Every collected slot passes its own check."""
    if intent == state.REATTEMPT:
        return valid_date(slots.get("date"), today) and valid_slot(slots.get("slot"))
    if intent == state.ADDRESS_UPDATE:
        return (
            bool(slots.get("house"))
            and bool(slots.get("landmark"))
            and valid_pincode(slots.get("pincode"))
        )
    if intent == state.PREPAID:
        return slots.get("consent") is True
    return True


def choose_outcome(intent, slots, today, confirmed, text=""):
    """The one place an intent becomes an end state.

    Returns an end state, or None if the conversation is not finished.
    Guards win over the model: if the customer asked for money back, the answer
    is no_promise whatever the model labelled the message.
    """
    if is_stop(text):
        return state.OPT_OUT
    if is_abuse(text):
        return state.CLOSE_POLITELY
    if is_money_ask(text):
        return state.NO_PROMISE

    if intent == state.OPT_OUT:
        return state.OPT_OUT
    if intent == state.RTO:
        return state.RTO
    if intent == state.REDIRECT:
        return state.REDIRECT

    if intent in (state.REATTEMPT, state.ADDRESS_UPDATE, state.PREPAID):
        if slots_valid(intent, slots, today) and confirmed:
            return intent
        return None

    return None
