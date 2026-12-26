"""The customer channel: a chat page a judge can open.

The brief's architecture puts a customer channel between the agent and the
delivery system - "a WhatsApp-style web chat you build" - and until now that
channel existed only as JSON from the two evaluator endpoints. A judge scoring
the conversation agent had no page to open.

This is that page, on the synthetic demo conversations. A reply runs the real
state machine, so the conversation actually moves: the next agent turn appears,
and when the outcome lands the page shows the write that would go to the
delivery system, labelled simulated.

Three things it cannot do, by construction rather than by intention.

It cannot reach the delivery system. The channel below has no network client at
all, and its write methods raise, so a future change that starts calling them
fails loudly instead of quietly writing to a real shipment.

It cannot create conversations. Only the six demo ids are playable, and those are
fixed rows created by the demo button.

It cannot write to the real ledger. `reserve()` reports "already done", which is
the path `flow.write` takes to close a conversation without calling the TMS, so a
demo turn leaves the write table exactly as it was.
"""

import datetime as dt
import json
import os

from . import extras, flow, state, store as store_module, tms as tms_module

# A judge can play a conversation until the outcome lands, then a few turns more
# to see that a finished conversation stays finished. Eight customer turns is
# generous for that and cheap for us: the page is public and the model is on a
# free tier until 31 January.
TURN_CAP = 8

# The four, one per language the pilot speaks, and the kind of thing a customer
# sends at the point these demo conversations are at: a read-back waiting for an
# answer.
SAMPLES = (
    ("English", "en", "Yes, that works for me"),
    ("Hinglish", "hinglish", "Haan sahi hai"),
    ("हिंदी", "hi", "हाँ, ठीक है"),
    ("தமிழ்", "ta", "ஆம், சரி"),
)

LANGUAGE_NAMES = {"en": "English", "hinglish": "Hinglish", "hi": "हिंदी", "ta": "தமிழ்"}


class SimulatedChannel:
    """A delivery system that is not there.

    No HTTP client, no key, no URL. `serviceable` answers yes so an address turn
    can finish; the write methods raise, because reaching one would mean the demo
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


def playable(conversation_id):
    return conversation_id in extras.DEMO_IDS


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
    at = at or dt.datetime.now().astimezone().isoformat(timespec="seconds")
    conv, _ = flow.handle(conv, text, at, SimulatedStore(store),
                          SimulatedChannel(), dt.date.today())
    store.save(conv, at)
    return conv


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
        rows.append(f"<tr>{right}{left}</tr>\n")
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
        payload = "(the slots this write needs are not on the demo record)"
    return (f'<p class="sub">Outcome <b>{extras.esc(outcome)}</b>. The write that '
            f"would go to the delivery system: <code>POST "
            f"/shipments/{extras.esc(conv.get('awb'))}/{extras.esc(action)}</code> "
            f"<code>{extras.esc(payload)}</code> &middot; <b>simulated</b>, nothing "
            "left this page, and this conversation is synthetic.</p>\n")


def reply_forms(conv, conversation_id):
    if customer_turns(conv) >= TURN_CAP:
        return (f'<p class="empty">This demo conversation has reached its cap of '
                f"{TURN_CAP} customer turns, so it stops here: the cap is what keeps "
                "a public page from running up a model bill. The demo button does "
                "not reset a conversation that already exists - open another one "
                "below.</p>\n")
    if conv.get("state") in state.FINAL or conv.get("state") == state.HUMAN_TAKEOVER:
        note = ("This conversation has ended, so the machine stays quiet."
                if conv.get("state") in state.FINAL
                else "A person holds this conversation, so the machine stays quiet.")
        return f'<p class="sub">{note} Open another one below.</p>\n'

    samples = " &middot; ".join(
        f'<form method="post" action="/play/{extras.esc(conversation_id)}" '
        f'style="display:inline"><input type="hidden" name="text" '
        f'value="{extras.esc(text)}"><button>{extras.esc(text)}</button>'
        f'<span class="sub"> {extras.esc(label)}</span></form>'
        for label, _language, text in SAMPLES)
    return (f'<form method="post" action="/play/{extras.esc(conversation_id)}">'
            '<p><input name="text" size="60" placeholder="Type as the customer" '
            'autocomplete="off"> <button>Send as the customer</button></p></form>\n'
            f'<p class="sub">Or send one of these, one per language:<br>{samples}'
            "</p>\n")


def other_demos(conversation_id):
    links = " &middot; ".join(
        f'<a href="/play/{extras.esc(other)}">{extras.esc(other)}</a>'
        for other in extras.DEMO_IDS if other != conversation_id)
    return f'<p class="sub">Other demo conversations: {links}</p>\n'


def model_note():
    """Said only when there is no model: a typed reply then goes to a person.

    The sample replies do not need one - they answer a read-back, which the
    state machine reads itself - so the page stays playable either way, and a
    judge is told which of the two they are looking at instead of finding out
    from a hand-off.
    """
    if os.environ.get("LLM_API_KEY"):
        return ""
    return ("<p class=\"sub\"><b>No model is configured in this deployment.</b> A "
            "typed reply is read by the keyword fallback and will usually go to a "
            "person; the four sample replies answer the read-back, which the code "
            "reads without a model.</p>\n")


def render(conv, conversation_id):
    body = [
        "<h1>Play the customer</h1>\n",
        '<p class="sub">This is the customer channel: the chat a customer would '
        "see. Every reply runs the real state machine - guards, slot validation, "
        "the read-back and the outcome - on a <b>synthetic</b> conversation, and "
        "nothing here can reach the delivery system. The small grey line under "
        "each agent turn is what the code did with the message before it.</p>\n",
        f'<p class="sub">{extras.esc(conv.get("brand") or "-")} &middot; '
        f'reason {extras.esc(conv.get("reason_code") or "-")} &middot; '
        f'language {extras.esc(LANGUAGE_NAMES.get(conv.get("language"), conv.get("language") or "-"))} '
        f'&middot; state {extras.esc(conv.get("state"))}</p>\n',
        model_note(),
        transcript(conv),
        outcome_block(conv),
        reply_forms(conv, conversation_id),
        other_demos(conversation_id),
    ]
    return extras.page("NDR rescue: play the customer",
                       f"/play/{conversation_id}", "".join(body))
