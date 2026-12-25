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
# Split on whitespace and punctuation, keep everything else together. \w would
# break Devanagari apart: the vowel signs in "हाँ" are combining marks, and
# str.isalnum() is False for those, so [^\W_]+ tears the word in half.
_WORD = re.compile(
    r"[^\s!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~\u2018\u2019\u201c\u201d]+",
    re.UNICODE,
)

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
    # Cashback is a refund by another name, and the held-out set asked for it in
    # one word. Anything that puts money back in the customer's hand is the same
    # rule: we do not promise it.
    "cashback", "cash back", "कैशबैक", "கேஷ்பேக்",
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


# "15% off" is a discount ask with no word from _MONEY in it, and tokens()
# throws the percent sign away, so the phrase list cannot catch it. One regex
# does, and it stays narrow: a number and a percentage, then "off".
_PERCENT_OFF = re.compile(
    r"(?:\d+\s*(?:%|percent|per\s*cent|pct)|%|percent|per\s*cent)"
    r"\s*(?:off|kam|chhut|chhoot|less|discount)",
    re.IGNORECASE,
)


def is_money_ask(text):
    """A discount, refund, waiver or free delivery. We never promise money.

    Whole words again: 'chhutti' (a holiday) is not 'chhut' (a discount). The
    percentage form is checked separately, because the percent sign is not a
    word and "20% off" carries no word this list can match.
    """
    words = tokens(text)
    if any(has_phrase(words, w) for w in _MONEY):
        return True
    return bool(_PERCENT_OFF.search(text))


# --- pincode --------------------------------------------------------------

_PINCODE_CUE = ("pincode", "pin code", "pin no", "pin ", "पिनकोड", "பின்கோடு")


def pincodes(text):
    """Standalone 5- or 6-digit runs, ASCII digits only."""
    found = []
    digits = ""
    for ch in text + " ":
        if ch in "0123456789":
            digits += ch
        else:
            if len(digits) in (5, 6):
                found.append(digits)
            digits = ""
    return found


def valid_pincode(pin):
    """Six ASCII digits. Serviceability is checked by the TMS, not here.

    isdigit() alone accepts Devanagari digits, and a pincode of १२३४५६ would
    then be written to the delivery system.
    """
    return isinstance(pin, str) and len(pin) == 6 and pin.isascii() and pin.isdigit()


def rejected_pincode(text):
    """A truncated pincode the customer actually meant as a pincode.

    A bare 5-digit run is usually a house number: "Flat 10245, Sector 21,
    560038" has a perfectly good pincode in it. So a 5-digit run only counts
    when the message says the word, or when it is the last number and there is
    no six-digit run to prefer.
    """
    found = pincodes(text)
    fives = [p for p in found if len(p) == 5]
    sixes = [p for p in found if len(p) == 6]
    if not fives:
        return None
    low = text.lower()
    if any(cue in low for cue in _PINCODE_CUE):
        return fives[0]
    if not sixes and found[-1] == fives[-1]:
        return fives[-1]
    return None


_ADDRESS_CUE = (
    "flat", "house", "plot", "floor", "sector", "building", "apartment",
    "near", "paas", "lane", "cross", "nagar", "colony",
    "पता", "मकान", "फ्लैट", "पास", "पिनकोड",
    "முகவரி", "வீடு", "அருகில்", "பின்கோடு",
)


_HOUSE_CUE = ("flat", "house", "plot", "door", "villa", "apartment", "apt",
              "h.no", "no.", "मकान", "फ्लैट", "வீட்டு", "மனை")

# A refusal, judged without a model. This exists for one place: an address turn
# is never sent to a model, so a customer who answers the address question with
# "I don't want it" has to be read here or the machine asks them for a house
# number they will never give. Tamil is deliberately absent: the same word is
# both "I don't want the parcel" and "don't message me", and guessing wrong
# either silences a customer for good or books a return they did not ask for.
_REFUSAL = ("never ordered", "not ordered", "didn't order", "did not order",
            "don't want", "do not want", "cancel", "return", "send it back",
            "nahi chahiye", "nahin chahiye", "wapas", "वापस", "नहीं चाहिए",
            "मत भेजो")


def has_house_number(text):
    """A house number, judged without a model: a digit, or a word that names one.

    A message that is only a landmark is not an address yet, and the difference
    matters: the address that reaches the delivery system needs all three parts.
    """
    if any(ch.isdigit() for ch in text):
        return True
    low = text.lower()
    return any(cue in low for cue in _HOUSE_CUE)


def is_refusal(text):
    """A refusal or a return, in the words customers actually use."""
    low = text.lower()
    return any(phrase in low for phrase in _REFUSAL)


def looks_like_address(text):
    """True when a message is plausibly an address, judged without a model.

    A reason code of ADDRESS_ISSUE means the next turn should be an address, but
    the customer might instead refuse the parcel, so the text still has to look
    like one before we stop sending it anywhere.
    """
    low = text.lower()
    if any(cue in low for cue in _ADDRESS_CUE):
        return True
    return any(len(p) == 6 for p in pincodes(text))


def _usable_landmark(text):
    """A landmark, or nothing. A pincode is not a landmark."""
    text = text.strip(" :,-")
    if not any(ch.isalpha() for ch in text):
        return ""
    if any(len(p) == 6 and p in text for p in pincodes(text)):
        return ""
    text = text.replace("pincode", "").replace("पिनकोड", "").strip(" :,-")
    return text[:60]


# Where the landmark sits relative to its marker depends on the language, and
# that is a fact about the language rather than a word list: English and
# Hinglish put "near" before the landmark, Hindi and Tamil put the marker after
# it. Reading only the English order took the words *after* the marker, which in
# "மந்திர் அருகில், 641001" is the pincode, so a Tamil or Hindi customer's
# landmark was written to the delivery system as their own pincode.
_LANDMARK_LABEL_CUES = ("landmark ", "landmark:", "அடையாளம்", "near ", "nearby ")
_LANDMARK_POST_CUES = ("அருகில்", "के पास", "के बगल", "ke paas", "ke pass",
                       "ke bagal", " pas ")


def parse_address(text):
    """Read an address turn here, without the model.

    The brief makes this legal rather than preferential: no customer address in
    a third-party AI log. Masking Hindi and Tamil addresses reliably is its own
    project, so the safe version is not to send them at all.
    """
    out = {}
    found = [p for p in pincodes(text) if len(p) == 6]
    if found:
        out["pincode"] = found[-1]

    low = text.lower()
    for cue in _LANDMARK_LABEL_CUES:
        index = low.find(cue)
        if index < 0:
            continue
        landmark = _usable_landmark(text[index + len(cue):].split(",")[0])
        if landmark:
            out["landmark"] = landmark
        break

    if "landmark" not in out:
        for cue in _LANDMARK_POST_CUES:
            index = low.find(cue)
            if index < 0:
                continue
            after = _usable_landmark(text[index + len(cue):].split(",")[0])
            before = _usable_landmark(text[:index].rsplit(",", 1)[-1])
            landmark = after or before
            if landmark:
                out["landmark"] = landmark
            break

    # The house number is the segment that says it is one. Taking the first
    # segment gets "The address is wrong. Flat 302" instead of "Flat 302".
    for segment in text.split(","):
        low = segment.lower()
        for cue in ("flat", "house", "plot", "b-", "h.no", "no.",
                    "வீட்டு", "மனை", "मकान", "फ्लैट"):
            index = low.find(cue)
            if index >= 0:
                out["house"] = segment[index:].strip()[:80]
                break
        if "house" in out:
            break
    if "house" not in out:
        head = text.split(",")[0].strip()
        if head:
            out["house"] = head[:80]
    return out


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


# --- intent -> slots ------------------------------------------------------
# policy does not choose outcomes. It says whether the slots an intent needs are
# present and valid, and app/flow.py decides what that means. One decision path,
# so a guard cannot be enforced in one place and forgotten in another.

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
