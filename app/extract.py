"""The only model call in the system.

One message in, one intent and a few slots out. The model does not choose a
transition, write a reply or touch the delivery system, so the worst it can do
is pick the wrong intent, which policy.py then refuses to act on.

If the call fails, times out, or returns anything that is not the JSON we asked
for, the answer is `unknown`, and `unknown` goes to a human.
"""

import json
import os
import re

import httpx

# Off-topic and redirect are different failures, so they are different intents:
# one is a customer talking about something else, the other is a customer asking
# for a person. Both end in the same outcome, but only the first is worth
# knowing about on its own, and neither is the same as "I did not understand".
OFF_TOPIC = "off_topic"

INTENTS = (
    "reattempt",        # wants it delivered on a specific day and slot
    "address_update",   # wants the address corrected
    "prepaid",          # will pay online instead of cash
    "rto",              # refuses delivery
    "opt_out",          # STOP or unsubscribe
    "no_promise",       # asks for a discount, refund, waiver or free delivery
    OFF_TOPIC,          # about something else entirely: cricket, the weather
    "redirect",         # wants a person or another department
    "close_politely",   # abuse, or ends the conversation
    "unknown",
)

SLOTS = ("date", "slot", "house", "landmark", "pincode", "consent")

_PHONE = re.compile(r"\+?\d[\d\s.-]{8,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def mask(text):
    """Strip anything that looks like a phone number or an email.

    Legal constraint, not a nicety: no customer phone numbers or addresses in
    third-party AI logs. Address turns never reach this file at all; this is the
    second line of defence for the turns that do.
    """
    text = _EMAIL.sub("[email]", text)
    return _PHONE.sub("[number]", text)


SYSTEM = """You read one customer message from an Indian delivery support chat and \
return JSON. You do not reply to the customer.

Return exactly this object and nothing else:
{"intent": "...", "slots": {...}, "language": "...", "script": "..."}

intent is one of:
reattempt         - they want the parcel, and name a day and/or time
address_update    - they give or correct an address
prepaid           - they agree to pay online instead of cash
rto               - they refuse the parcel, or insist they never ordered it
opt_out           - they ask to stop being messaged
no_promise        - they ask for a discount, refund, waiver or free delivery
off_topic         - about something else entirely: cricket, the weather, anything
                    that is not this delivery
redirect          - they ask for a person, or another department
close_politely    - abuse, or they end the conversation
unknown           - none of the above, or you are unsure

slots, only those present, never invented:
date       ISO yyyy-mm-dd, resolved against TODAY
slot       morning | afternoon | evening
house      house or flat number and building
landmark   a nearby landmark
pincode    6 digits, as a string
consent    true only if they clearly agree to pay online

language is en | hinglish | hi | ta. script is latin | devanagari | tamil.
TODAY is TODAY_ISO. The next attempt may be today or the three days after it, and
never a Sunday. If they name a day outside that, leave date out."""


def build_prompt(text, today):
    """The prompt holds literal JSON braces, so it is substituted, not formatted."""
    return SYSTEM.replace("TODAY_ISO", today.isoformat()), mask(text)


def _parse(raw):
    """Accept only the shape we asked for. Anything else is unknown."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {"intent": "unknown", "slots": {}}

    if not isinstance(data, dict):
        return {"intent": "unknown", "slots": {}}

    intent = data.get("intent")
    if intent not in INTENTS:
        intent = "unknown"

    slots = {}
    raw_slots = data.get("slots")
    if isinstance(raw_slots, dict):
        for key in SLOTS:
            value = raw_slots.get(key)
            if value in (None, "", False):
                continue
            # Types matter: a landmark sent as a list passes a truthiness check
            # and then gets interpolated into a message to the customer.
            if key == "consent":
                if isinstance(value, bool):
                    slots[key] = value
            elif isinstance(value, str):
                slots[key] = value.strip()

    out = {"intent": intent, "slots": slots}
    if data.get("language") in ("en", "hinglish", "hi", "ta"):
        out["language"] = data["language"]
    if data.get("script") in ("latin", "devanagari", "tamil"):
        out["script"] = data["script"]
    return out


def classify(text, today, language="en", client=None, model=None):
    """One message -> {intent, slots, language?, script?}.

    Never raises. A failure is `unknown`, which routes to a human.
    """
    system, body = build_prompt(text, today)
    payload = {
        "model": model or os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"language hint: {language}\nmessage: {body}"},
        ],
    }

    own = client is None
    try:
        if own:
            client = httpx.Client(
                base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
                headers={"Authorization": f"Bearer {os.environ.get('LLM_API_KEY', '')}"},
                timeout=float(os.environ.get("LLM_TIMEOUT_SECONDS", "12")),
            )
        response = client.post("/chat/completions", json=payload)
        if response.status_code == 400 and "response_format" in payload:
            # Not every OpenAI-compatible provider accepts response_format.
            # Asking for JSON in the prompt is weaker, but a classification that
            # fails is worth nothing, and _parse still rejects anything malformed.
            retry = {k: v for k, v in payload.items() if k != "response_format"}
            retry["messages"] = payload["messages"] + [
                {"role": "user", "content": "Reply with the JSON object only."}
            ]
            response = client.post("/chat/completions", json=retry)
        response.raise_for_status()
        raw = response.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return {"intent": "unknown", "slots": {}}
    finally:
        if own:
            client.close()

    return _parse(raw)
