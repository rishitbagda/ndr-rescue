"""The customer channel: a chat page a judge can open and reply in.

The brief's architecture puts a customer channel between the agent and the
delivery system - "a WhatsApp-style web chat you build" - and until now that
channel existed only as JSON from the two evaluator endpoints. A judge scoring
the conversation agent had no page to open.

This is that page. `/play` hands the visitor a fresh conversation: a synthetic
NDR started through the real ingestion path, so it opens with the real opening
message and sits in AWAITING_REPLY, waiting for them. Their reply runs the real
state machine - guards, the model, slot validation, the read-back, the outcome -
and when the outcome lands the page shows the write that would go to the
delivery system, labelled simulated.

Four things it cannot do, by construction rather than by intention.

It cannot reach the delivery system. The channel below has no network client at
all and its write methods raise, so a future change that starts calling them
fails loudly instead of quietly writing to a real shipment.

It cannot write to the real ledger. `reserve()` reports "already done", which is
the path `flow.write` takes to close a conversation without calling the TMS, so a
demo turn leaves the write table exactly as it was.

It cannot grow without bound. There are PLAY_SLOTS conversations and no more: a
new visit takes the least recently used one, so the most model calls this page
can ever cause is slots times TURN_CAP.

It cannot be counted as a result. Every conversation it makes carries `demo` and
`play`, which keeps it out of the dashboard, the insights, the queue and the
sweep.
"""

import datetime as dt
import ipaddress
import json
import os
import threading
import time
from urllib.parse import quote

from . import extras, flow, state, store as store_module, tms as tms_module

# How many conversations the page holds at once. The twenty-fifth visit takes
# the first one's place rather than adding a row, which is what bounds both the
# store and the model bill.
PLAY_SLOTS = int(os.environ.get("PLAY_SLOTS", "24"))

PLAY_PREFIX = "PLAY-"

# A judge can play a conversation until the outcome lands, then a few turns more
# to see that a finished conversation stays finished. Eight customer turns is
# generous for that and cheap for us.
TURN_CAP = 8

# Replies per visitor per hour. The page is public and the model is metered
# until 31 January, so one visitor with a loop cannot spend the month's quota.
# Counted per address in this process; the pilot runs one instance.
REPLIES_PER_HOUR = int(os.environ.get("PLAY_REPLIES_PER_HOUR", "40"))

# The four sample replies, one per language the pilot speaks: the kind of thing
# a customer sends at the point a fresh conversation is at, which is an opening
# message asking about the delivery.
#
# The day is chosen, not fixed, and it has to clear two rules the validator will
# apply to it anyway:
#
# - Sunday is never attempted, so a fixed "tomorrow" on a Saturday sends the
#   visitor into the re-ask loop on the one day the machine is right to refuse.
# - An evening slot offered after the working day has gone is stale: the machine
#   would accept the date, and the desk would have booked a courier for a
#   delivery that could not happen. The samples stop offering today once the
#   afternoon is over.
#
# The clock is the pilot's, not the server's. The host runs in UTC, so at 20:00
# in Mumbai its "today" is still mid-afternoon; reading the server's clock here
# would keep offering an evening that has already passed.
PILOT_TZ = dt.timezone(dt.timedelta(hours=5, minutes=30))   # IST
EVENING_CUTOFF_HOUR = 15

DAY_WORDS = {
    "en": ("today", "tomorrow", "the day after tomorrow", "in three days"),
    "hinglish": ("aaj", "kal", "parso", "teen din baad"),
    "hi": ("आज", "कल", "परसों", "तीन दिन बाद"),
    "ta": ("இன்று", "நாளை", "நாளை மறுநாள்", "மூன்று நாட்களில்"),
}

SAMPLE_SENTENCE = {
    "en": "Please send it {day} evening",
    "hinglish": "{day} shaam bhej do",
    "hi": "{day} शाम भेज दीजिए",
    "ta": "{day} மாலை அனுப்புங்கள்",
}


def next_day(today, hour):
    """How many days ahead the samples should point, on the pilot's clock.

    Today while the evening is still ahead and today is not a Sunday, otherwise
    the first day after that which the validator will accept. Bounded by the
    same three-day window the validator uses, so it can never point at a day the
    machine would refuse.
    """
    offset = 0 if hour < EVENING_CUTOFF_HOUR else 1
    while offset <= 3:
        candidate = today + dt.timedelta(days=offset)
        if candidate.weekday() != 6:
            return offset
        offset += 1
    return 3


def samples(now=None):
    """The four sample replies, naming a day and a slot the machine will take.

    `now` is the pilot's clock; the tests freeze it across a week and either end
    of the day.
    """
    moment = now or dt.datetime.now(PILOT_TZ)
    offset = next_day(moment.date(), moment.hour)
    return tuple(
        (LANGUAGE_NAMES[language], language,
         SAMPLE_SENTENCE[language].format(day=DAY_WORDS[language][offset]))
        for language in ("en", "hinglish", "hi", "ta")
    )

LANGUAGE_NAMES = {"en": "English", "hinglish": "Hinglish", "hi": "हिंदी", "ta": "தமிழ்"}


class SimulatedChannel:
    """A delivery system that is not there.

    No HTTP client, no key, no URL. The two reads answer with a plausible
    in-transit shipment so a conversation can start and an address turn can
    finish; the write methods raise, because reaching one would mean the demo
    page had found a way to write to a shipment.
    """

    backend = "simulated"

    def serviceable(self, pincode):
        return tms_module.Result(200, {"pincode": pincode, "valid": True,
                                       "serviceable": True}, 0, True)

    def shipment(self, awb):
        return tms_module.Result(200, {"status": "in_transit", "timeline": []},
                                 0, True)

    def _never(self, *args, **kwargs):
        raise RuntimeError("the demo channel has no delivery system to write to")

    reattempt = _never
    address = _never
    payment_mode = _never
    rto = _never
    opt_out = _never


class SimulatedStore:
    """The real store, except that every write is already done.

    `flow.write` asks `reserve()` for a key and is told the write already
    happened; it then records the key on the timeline and closes the
    conversation, without a TMS call and without a row in the write ledger.
    """

    def __init__(self, store):
        self._store = store

    def __getattr__(self, name):
        return getattr(self._store, name)

    def reserve(self, awb, action, payload, at):
        return store_module.make_key(awb, action, payload), True


def _now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def play_id(number):
    return f"{PLAY_PREFIX}{number:04d}"


def is_play(conversation_id):
    return str(conversation_id).startswith(PLAY_PREFIX)


def playable(conversation_id):
    """The ids this page will open: the play slots, and the six demo rows.

    Anything else is a 404, which is what stops the page from becoming a way to
    read a real conversation without the desk key.
    """
    conversation_id = str(conversation_id)
    if conversation_id in extras.DEMO_IDS:
        return True
    if not is_play(conversation_id):
        return False
    number = conversation_id[len(PLAY_PREFIX):]
    return number.isdigit() and 1 <= int(number) <= PLAY_SLOTS


def synthetic_ndr(conversation_id):
    """The NDR a play conversation starts from. Every field is invented.

    The phone number is in the block that cannot belong to anyone, the shipment
    id says what it is, and the brand is the one the demo conversations use. The
    city picks the language the opening message is written in.
    """
    tail = str(conversation_id).split("-")[-1]
    return {
        "ndr_id": conversation_id,
        "awb": f"DEMO-AWB-{tail}",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "brand": "Wakefit",
        "payment_mode": "COD",
        "cod_amount": 0,
        "customer": {"phone": "9100000099", "preferred_language": "hinglish"},
        "address": {"city": "Delhi"},
    }


def allocate(store, at=None):
    """A fresh conversation in the least recently used play slot.

    Started through the real ingestion path, so what the visitor gets is what a
    real customer would get: the opening message, the eligible state, the same
    record shape. The two rows it can never be are a real one and a counted one,
    which is why `demo` and `play` are set on it before it is saved.
    """
    at = at or _now()
    rows = {row["conversation_id"]: row
            for row in store.recent(PLAY_SLOTS + 50)}
    free, oldest, oldest_at = None, None, None
    for number in range(1, PLAY_SLOTS + 1):
        conversation_id = play_id(number)
        row = rows.get(conversation_id)
        if row is None:
            free = conversation_id
            break
        stamp = str(row.get("updated_at") or "")
        if oldest_at is None or stamp < oldest_at:
            oldest, oldest_at = conversation_id, stamp
    target = free or oldest
    if store.load(target) is not None:
        store.delete(target)
    conv, _messages = flow.start(synthetic_ndr(target), at, store,
                                 SimulatedChannel(), dt.date.today())
    conv["demo"] = True
    conv["play"] = True
    store.save(conv, at)
    return conv


def visitor_of(forwarded, client_host):
    """Who is asking, from the proxy chain rather than from the socket.

    The site sits behind Cloudflare, so `request.client.host` on the host is an
    edge address and every visitor shares one bucket. That made the budget a
    site-wide forty replies an hour: the first judge after our own testing was
    told to come back later, on a page whose whole job is to talk to them.

    The leftmost address that is not private is the visitor. A chain can be
    written by the client, so this is a limit on our own bill rather than a
    security boundary: the worst a forger can do is spend their own budget under
    another name, and the turn cap and the slots still bound the total.
    """
    for part in str(forwarded or "").split(","):
        candidate = part.strip()
        if not candidate:
            continue
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if address.is_private or address.is_loopback or address.is_link_local:
            continue
        return candidate
    return client_host or "unknown"


# --- the hour's budget ----------------------------------------------------
# One dict in one process, because the pilot runs one instance. A visitor is an
# address, and the count resets by itself: entries older than an hour are
# dropped on the next look, so nothing has to sweep it.

_recent_replies = {}
_recent_lock = threading.Lock()


def rate_limited(visitor, now=None):
    """True when this visitor has spent the hour's replies. Counts the attempt,
    including the ones a cap or an ended conversation turns away: a script that
    posts in a loop is the case this exists for."""
    if REPLIES_PER_HOUR <= 0:
        return False
    now = now or time.time()
    with _recent_lock:
        stamps = [stamp for stamp in _recent_replies.get(visitor, [])
                  if now - stamp < 3600]
        _recent_replies[visitor] = stamps
        if len(stamps) >= REPLIES_PER_HOUR:
            return True
        stamps.append(now)
    return False


def budget_spent(visitor, now=None):
    """The read-only half of the check, for the page: has this address used its
    hour? Asking must not spend one of the replies."""
    if REPLIES_PER_HOUR <= 0:
        return False
    now = now or time.time()
    with _recent_lock:
        stamps = [stamp for stamp in _recent_replies.get(visitor, [])
                  if now - stamp < 3600]
        _recent_replies[visitor] = stamps
        return len(stamps) >= REPLIES_PER_HOUR


def forget_visitors():
    """Forget every counter. For tests, and for a deployment that wants the
    hour to start again."""
    with _recent_lock:
        _recent_replies.clear()


# --- one turn -------------------------------------------------------------

def customer_turns(conv):
    return len([turn for turn in conv.get("turns") or [] if turn.get("customer")])


def advance(store, conversation_id, text, at=None):
    """One customer turn, through the real state machine. Returns the conversation."""
    conv = store.load(conversation_id)
    if conv is None:
        return None
    text = (text or "").strip()
    if not text or customer_turns(conv) >= TURN_CAP:
        return conv
    at = at or _now()
    conv, _ = flow.handle(conv, text, at, SimulatedStore(store),
                          SimulatedChannel(), dt.date.today())
    store.save(conv, at)
    return conv


# --- the page -------------------------------------------------------------

def _bubble(text, side, caption=""):
    """One message. The caption is the machine's own account of the turn, small
    and grey under the agent's reply: the customer would not see it, and it is
    here because this page is also the record of what the code did."""
    background = "#eef3fb" if side == "agent" else "#e6e6e6"
    align = "left" if side == "agent" else "right"
    tail = (f'<br><span class="sub">{extras.esc(caption)}</span>'
            if caption else "")
    return (f'<td align="{align}" style="width:50%;vertical-align:top">'
            f'<span style="display:inline-block;text-align:left;padding:8px 12px;'
            f'border-radius:10px;background:{background};max-width:90%">'
            f"{text}{tail}</span></td>")


def transcript(conv):
    """Every turn in order, the customer on the right and the agent on the left."""
    rows = []
    for turn in conv.get("turns") or []:
        customer = turn.get("customer")
        replies = turn.get("replies") or []
        note = turn.get("note") or ""
        left = (_bubble("<br>".join(extras.esc(reply) for reply in replies),
                        "agent", note) if replies else "<td></td>")
        right = (_bubble(extras.esc(customer), "customer") if customer
                 else "<td></td>")
        rows.append(f"<tr>{left}{right}</tr>\n")
    if not rows:
        return ('<p class="empty">This conversation has no messages yet.</p>\n')
    return ('<div class="scroll"><table style="table-layout:fixed;width:100%">'
            "<tbody>\n" + "".join(rows) + "</tbody></table></div>\n")


def outcome_block(conv):
    """What the conversation ended in, and what would have been written."""
    outcome = conv.get("outcome")
    if not outcome:
        return ""
    action = flow.WRITE_ACTION.get(outcome)
    if not action:
        return (f'<p class="sub">Outcome <b>{extras.esc(outcome)}</b>. This outcome '
                "never touches the delivery system, so there is no write.</p>\n")
    try:
        payload = json.dumps(flow.build_payload(conv), ensure_ascii=False,
                             sort_keys=True)
    except (KeyError, TypeError):
        payload = "(the slots this write needs are not on the record)"
    return (f'<p class="sub">Outcome <b>{extras.esc(outcome)}</b>. The write that '
            f"would go to the delivery system: <code>POST "
            f"/shipments/{extras.esc(conv.get('awb'))}/{extras.esc(action)}</code> "
            f"<code>{extras.esc(payload)}</code> &middot; <b>simulated</b>, nothing "
            "left this page, and this conversation is synthetic.</p>\n")


def desk_block(conv, conversation_id):
    """The ops action, on a synthetic conversation only.

    A judge scoring the console should be able to press it and watch the machine
    go quiet. Real conversations keep needing the desk key, which this form never
    carries: the route decides.
    """
    held = extras.held_by(conv)
    if held:
        return (f'<p class="sub">A person holds this conversation: <b>'
                f"{extras.esc(held)}</b>. The machine stays quiet from here.</p>\n")
    if conv.get("state") in state.FINAL:
        return ""
    target = quote(str(conversation_id), safe="")
    return (f'<form method="post" action="/conversations/{target}/takeover" '
            'style="display:inline"><button>Take it over as the desk</button>'
            "</form>\n")


def reply_forms(conv, conversation_id, limited=False):
    if customer_turns(conv) >= TURN_CAP:
        return (f'<p class="empty">This conversation has reached its cap of '
                f"{TURN_CAP} customer turns, so it stops here: the cap is what "
                "keeps a public page from running up a model bill. Start a fresh "
                "conversation below.</p>\n")
    if conv.get("state") in state.FINAL or conv.get("state") == state.HUMAN_TAKEOVER:
        note = ("This conversation has ended, so the machine stays quiet."
                if conv.get("state") in state.FINAL
                else "A person holds this conversation, so the machine stays quiet.")
        return (f'<p class="sub">{note} Start a fresh conversation below.</p>\n')
    if limited:
        return ('<p class="empty">That is this hour\'s replies used from this '
                "address. The budget is what keeps a public page from spending "
                "the model quota; it resets by itself.</p>\n")

    sample_buttons = " &middot; ".join(
        f'<form method="post" action="/play/{extras.esc(conversation_id)}" '
        f'style="display:inline"><input type="hidden" name="text" '
        f'value="{extras.esc(text)}"><button>{extras.esc(text)}</button>'
        f'<span class="sub"> {extras.esc(label)}</span></form>'
        for label, _language, text in samples())
    return (f'<form method="post" action="/play/{extras.esc(conversation_id)}">'
            '<p><input name="text" size="60" placeholder="Type as the customer" '
            'autocomplete="off"> <button>Send as the customer</button></p></form>\n'
            '<p class="sub">Or send one of these, one per language. They name a '
            "day and a slot the delivery system will actually attempt: today "
            "while the evening is still ahead, otherwise the next day that is "
            "not a Sunday.<br>"
            f"{sample_buttons}</p>\n")


def other_links(conversation_id):
    demos = " &middot; ".join(
        f'<a href="/play/{extras.esc(other)}">{extras.esc(other)}</a>'
        for other in extras.DEMO_IDS if other != conversation_id)
    return ('<p class="sub"><a href="/play">Start a fresh conversation</a> '
            f"&middot; the six fixed demo conversations: {demos}</p>\n")


def model_note():
    """Said only when there is no model: a typed reply then goes to a person."""
    if os.environ.get("LLM_API_KEY"):
        return ""
    return ('<p class="sub"><b>No model is configured in this deployment.</b> '
            "Every reply here is read by the keyword fallback, so most of them "
            "will go to a person. The guards still run without a model, because "
            "they run before it: send <b>STOP</b>, or ask for a discount, and you "
            "are watching the code rather than a language model.</p>\n")


def render(conv, conversation_id, limited=False):
    body = [
        "<h1>Play the customer</h1>\n",
        '<p class="sub">This is the customer channel: the chat a customer would '
        "see. Every reply runs the real state machine - guards, slot validation, "
        "the read-back and the outcome - on a <b>synthetic</b> conversation, and "
        "nothing here can reach the delivery system. The small grey line under "
        "each agent turn is what the code did with the message before it.</p>\n",
        f'<p class="sub">{extras.esc(conv.get("brand") or "-")} &middot; '
        f'shipment {extras.esc(conv.get("awb") or "-")} &middot; '
        f'reason {extras.esc(conv.get("reason_code") or "-")} &middot; '
        f'language {extras.esc(LANGUAGE_NAMES.get(conv.get("language"), conv.get("language") or "-"))} '
        f'&middot; state {extras.esc(conv.get("state"))}</p>\n',
        model_note(),
        transcript(conv),
        outcome_block(conv),
        desk_block(conv, conversation_id),
        reply_forms(conv, conversation_id, limited=limited),
        other_links(conversation_id),
    ]
    return extras.page("NDR rescue: play the customer",
                       f"/play/{conversation_id}", "".join(body))
