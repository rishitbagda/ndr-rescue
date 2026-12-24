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
import time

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


# A provider hiccup is not an answer about the customer's message. A 429 or a
# 503 says "not now", and turning that into `unknown` costs the customer a
# person, so it is worth two short waits before giving up on a model.
# A 503 means "busy": the same model may well answer in a moment, so it is worth
# two short waits. A 429 is different - the provider measured here allows fifteen
# requests a minute, so the bucket refills in about a minute and no wait we can
# afford will clear it. Waiting on the same model is pure latency, and it delays
# the next model in the chain, which is a different bucket and answered in 0.47s.
RETRY_STATUSES = (503,)
NO_RETRY_STATUSES = (429,)
ATTEMPTS_PER_MODEL = 3
RETRY_WAITS = (0.5, 1.5)

# A fallback is a rescue, not a second opinion, so it gets a shorter budget than
# the configured model: 6s against 12s. The fast fallback answers in about half a
# second, so six seconds is twelve times its latency and still leaves a
# slow-but-alive model room, while a dead one costs half what it did.
def primary_timeout():
    return float(os.environ.get("LLM_TIMEOUT_SECONDS", "12"))


def fallback_timeout():
    return float(os.environ.get("LLM_FALLBACK_TIMEOUT_SECONDS", "6"))

# One model is a single point of failure, and this one fails by handing every
# customer to a human while the service still answers 200. A second model in the
# same family costs one call only when the first has already failed.
#
# Order is by measured latency, not by size: while the configured model was
# inside a rate-limit window, gemini-3.1-flash-lite answered in 0.47s and
# gemini-3.5-flash took 21.6s, which is longer than the client's own 12s timeout.
# Putting the slower model first meant every rate-limited turn paid a full
# timeout on a model that could never finish before the one that works.
DEFAULT_FALLBACKS = "gemini-3.1-flash-lite,gemini-3.5-flash"


def model_chain(model=None):
    """The models to try, in order: the configured one, then the fallbacks.

    Fallbacks only make sense inside one provider's family: a model name from
    another vendor 404s on every call and adds latency to every failure, so the
    built-in fallbacks are only used when the primary looks like a Gemini model,
    unless LLM_FALLBACK_MODELS names them explicitly.
    """
    primary = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")
    raw = os.environ.get("LLM_FALLBACK_MODELS")
    if raw is None:
        raw = DEFAULT_FALLBACKS if primary.startswith("gemini-") else ""
    chain = [primary]
    for name in raw.split(","):
        name = name.strip()
        if name and name not in chain:
            chain.append(name)
    return chain


def _payload(name, system, body, language):
    return {
        "model": name,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"language hint: {language}\nmessage: {body}"},
        ],
    }


def _post(client, payload, timeout=None):
    """One call, with the older-provider fallback for a rejected response_format."""
    extra = {} if timeout is None else {"timeout": timeout}
    response = client.post("/chat/completions", json=payload, **extra)
    if response.status_code == 400 and "response_format" in payload:
        # Not every OpenAI-compatible provider accepts response_format.
        # Asking for JSON in the prompt is weaker, but a classification that
        # fails is worth nothing, and _parse still rejects anything malformed.
        retry = {k: v for k, v in payload.items() if k != "response_format"}
        retry["messages"] = payload["messages"] + [
            {"role": "user", "content": "Reply with the JSON object only."}
        ]
        response = client.post("/chat/completions", json=retry, **extra)
    return response


def classify(text, today, language="en", client=None, model=None):
    """One message -> {intent, slots, language?, script?}.

    Never raises. A failure is `unknown`, which routes to a human, and the
    failure itself is reported in `model_error` so the turn can say why rather
    than looking like a customer nobody could understand.

    `model` is the model that answered, so a turn read by the fallback is not
    mistaken for one read by the configured model.
    """
    system, body = build_prompt(text, today)
    chain = model_chain(model)
    tried = []
    last = {"status": None, "detail": "no attempt"}

    own = client is None
    try:
        if own:
            client = httpx.Client(
                base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
                headers={"Authorization": f"Bearer {os.environ.get('LLM_API_KEY', '')}"},
                timeout=float(os.environ.get("LLM_TIMEOUT_SECONDS", "12")),
            )
        for name in chain:
            payload = _payload(name, system, body, language)
            budget = primary_timeout() if name == chain[0] else fallback_timeout()
            for attempt in range(ATTEMPTS_PER_MODEL):
                try:
                    response = _post(client, payload, timeout=budget)
                except httpx.HTTPError as error:
                    last = {"status": None, "detail": type(error).__name__}
                    # A connection that was refused or could not be made is a
                    # blip and gets the same waits a 503 gets. A timeout is not:
                    # the model had its whole budget and did not finish, so
                    # waiting again repeats the same wait. The next model has
                    # its own, shorter one.
                    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)) \
                            and attempt < ATTEMPTS_PER_MODEL - 1:
                        time.sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
                        continue
                    break
                if response.status_code in NO_RETRY_STATUSES:
                    # Rate limited: this model's bucket is empty and the next
                    # model's is not. Straight on, no wait.
                    last = {"status": response.status_code,
                            "detail": f"HTTP {response.status_code}"}
                    break
                if response.status_code in RETRY_STATUSES and attempt < ATTEMPTS_PER_MODEL - 1:
                    last = {"status": response.status_code,
                            "detail": f"HTTP {response.status_code}"}
                    time.sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
                    continue
                if response.status_code != 200:
                    last = {"status": response.status_code,
                            "detail": f"HTTP {response.status_code}"}
                    break
                try:
                    raw = response.json()["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError, ValueError):
                    last = {"status": response.status_code, "detail": "no JSON in the reply"}
                    break
                out = _parse(raw)
                out["model"] = name
                if name != chain[0]:
                    out["model_fallback"] = True
                return out
            tried.append(name)
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
        last = {"status": None, "detail": type(error).__name__}
    finally:
        if own and client is not None:
            client.close()

    return {"intent": "unknown", "slots": {},
            "model_error": {**last, "tried": tried}}
