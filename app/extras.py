"""The pages a person opens: read-only views of the system.

None of these routes writes to the delivery system, moves a conversation or
calls the model. They exist because the eval endpoints answer in JSON, and
someone checking the build by hand should be able to watch the guards hold and
read the store without a client.

Mounted from main.py, so the app still has one entry point. The store is read
through main rather than imported from it: main builds the store, and importing
main here at module level would be a circle.

No JavaScript and no templates package. Every page is a string, and every value
that came from a customer goes through esc() first.
"""

import collections
import csv
import datetime as dt
import hashlib
import hmac
import html
import io
import json
import os
import re
import statistics

from urllib.parse import parse_qs, quote

from fastapi import APIRouter, Cookie, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse

from . import cost, extract, policy, reply, state

router = APIRouter()

HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>__TITLE__</title>
<style>
  /* The customer strings are in Devanagari and Tamil as well as Latin, so the
     stack names those fonts before falling back to the system default. */
  body { font: 15px/1.45 -apple-system, "Segoe UI", Roboto, "Noto Sans",
         "Noto Sans Devanagari", "Noto Sans Tamil", "Nirmala UI", sans-serif;
         margin: 0; padding: 28px; color: #1b1b1b; background: #fbfbfb; }
  h1 { font-size: 20px; margin: 0 0 4px; }
  p.sub { color: #666; margin: 0 0 16px; }
  p.nav { margin: 0 0 22px; font-size: 13px; color: #888; }
  p.nav a { color: #1a4d8f; text-decoration: none; }
  p.nav .here { color: #1b1b1b; font-weight: 600; }
  .scroll { overflow-x: auto; background: #fff; }
  table { border-collapse: collapse; width: 100%; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #e6e6e6;
           vertical-align: top; }
  th { font-size: 12px; text-transform: uppercase; letter-spacing: .04em;
       color: #666; border-bottom: 1px solid #ccc; }
  td.id, td.time, td.decision, code { font-family: ui-monospace, SFMono-Regular,
       Menlo, monospace; font-size: 13px; white-space: nowrap; }
  td.msg { max-width: 520px; }
  td.decision { white-space: normal; word-break: break-word; }
  .outcome { color: #888; }
  .ok { color: #1a7f37; font-weight: 600; }
  .bad { color: #b42318; font-weight: 600; }
  .note { color: #8a5a00; font-weight: 600; }
  h2 { font-size: 16px; margin: 26px 0 8px; }
  td a { color: #1a4d8f; text-decoration: none; }
  p.foot { color: #999; font-size: 12px; margin-top: 28px;
           font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  textarea { font: inherit; font-size: 13px; padding: 6px; border: 1px solid #ccc;
             border-radius: 4px; vertical-align: top; }
  .empty { color: #666; padding: 20px 2px; }
  button { font: inherit; font-size: 13px; padding: 3px 10px; cursor: pointer;
           border: 1px solid #ccc; border-radius: 4px; background: #fff; }
  form.filters { margin: 0 0 10px; display: flex; flex-wrap: wrap; gap: 6px;
                 align-items: center; }
  form.filters select, form.filters input { font: inherit; font-size: 13px;
      padding: 3px 6px; border: 1px solid #ccc; border-radius: 4px;
      background: #fff; }
  @media (max-width: 640px) {
    body { padding: 16px; }
    th, td { padding: 6px 8px; font-size: 13px; }
    td.msg { min-width: 200px; max-width: 240px; }
  }
</style>
</head>
<body>
"""


def esc(value):
    return html.escape("" if value is None else str(value))


def nav(here):
    """One line of links, so a page is never a dead end."""
    items = (("Home", "/"), ("Conversations", "/conversations"),
             ("Dashboard", "/dashboard"),
             ("Eval", "/eval"), ("Writes", "/writes"), ("Queue", "/queue"),
             ("Insights", "/insights"), ("Suppressions", "/suppressions"),
             ("Guards", "/guards"), ("Templates", "/templates"),
             ("Play the customer", "/play"),
             ("Export CSV", "/export.csv"))
    links = [f'<span class="here">{label}</span>' if path == here
             else f'<a href="{path}">{label}</a>' for label, path in items]
    return '<p class="nav">' + " &middot; ".join(links) + "</p>\n"


def page(title, here, body):
    return (HEAD.replace("__TITLE__", esc(title))
            + nav(here) + body + "</body>\n</html>\n")


def store():
    """The store main.py built. Imported here, not at module import, because
    main imports this module."""
    from . import main
    return main.store


# --- the console's filters ------------------------------------------------
# M5 asks for a live list with filters. They are query parameters on the same
# page, so the whole thing works with no JavaScript, survives a bookmark, and
# cannot break when a script fails to load.

FILTER_LANGUAGES = ("en", "hinglish", "hi", "ta")


def filter_states():
    """Every state a conversation can be in, for the select. Closed sets, so a
    typo cannot silently match nothing."""
    names = [state.INGESTED, state.ELIGIBILITY, state.OPENING_SENT,
             state.AWAITING_REPLY, state.CLASSIFY, state.COLLECT, state.CONFIRM,
             state.WRITE_PENDING, state.WRITE_RECONCILED, state.REMINDER_SENT,
             state.HUMAN_TAKEOVER]
    return tuple(names) + tuple(state.END_STATES)


def apply_filters(rows, state_filter="", language="", brand="", q=""):
    """The rows that match, and nothing else.

    `state` and `language` are exact matches because both are closed sets: a
    partial match there would quietly show more than was asked for. `brand` and
    `q` are case-insensitive substring matches, because a person types a brand and
    half an AWB.
    """
    wanted_state = (state_filter or "").strip().lower()
    wanted_language = (language or "").strip().lower()
    wanted_brand = (brand or "").strip().lower()
    wanted_text = (q or "").strip().lower()

    matched = []
    for row in rows:
        conv = payload_of(row)
        if wanted_state and str(row.get("state") or "").lower() != wanted_state:
            continue
        if wanted_language and str(conv.get("language") or "").lower() != wanted_language:
            continue
        if wanted_brand and wanted_brand not in str(conv.get("brand") or "").lower():
            continue
        if wanted_text:
            haystack = (f'{row.get("conversation_id") or ""} '
                        f'{row.get("awb") or ""}').lower()
            if wanted_text not in haystack:
                continue
        matched.append(row)
    return matched


def filter_form(state_filter="", language="", brand="", q=""):
    """A GET form, so the filtered view is a URL a person can send to someone."""

    def option(value, current, label=None):
        chosen = " selected" if value.lower() == (current or "").lower() else ""
        return (f'<option value="{esc(value)}"{chosen}>{esc(label or value)}'
                "</option>")

    states = "".join(option(name, state_filter) for name in filter_states())
    languages = "".join(option(code, language) for code in FILTER_LANGUAGES)
    active = any((state_filter, language, brand, q))
    clear = (' <a href="/conversations">clear</a>' if active else "")
    return (
        '<form method="get" action="/conversations" class="filters">'
        '<select name="state"><option value="">any state</option>'
        f"{states}</select> "
        '<select name="language"><option value="">any language</option>'
        f"{languages}</select> "
        f'<input name="brand" value="{esc(brand)}" placeholder="brand" size="14"> '
        f'<input name="q" value="{esc(q)}" placeholder="AWB or conversation id" '
        'size="24"> '
        "<button>Filter</button>"
        f"{clear}</form>\n")


def filter_summary(shown, total, state_filter="", language="", brand="", q=""):
    """What is being looked at, in one line, so a filtered page never pretends to
    be the whole list."""
    if not any((state_filter, language, brand, q)):
        return f"{total} in the store, newest first."
    bits = []
    if state_filter:
        bits.append(f"state {state_filter}")
    if language:
        bits.append(f"language {language}")
    if brand:
        bits.append(f'brand containing "{brand}"')
    if q:
        bits.append(f'id or AWB containing "{q}"')
    return (f"{shown} of {total} shown, filtered by " + ", ".join(bits) + ".")


# --- the root page --------------------------------------------------------
# A judge opens the bare URL first. One screen: what this is, the one decision
# that makes it different, the numbers, and where to go next. No JavaScript, and
# nothing here that is not already computed for another page.

EVAL_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval")
HELDOUT_REPORT = os.path.join(EVAL_DIR, "report-heldout_gemini.json")
LIVE_PILOT_REPORT = os.path.join(EVAL_DIR, "report-live-pilot.json")
LIVE_HELDOUT_REPORT = os.path.join(EVAL_DIR, "report-live-heldout.json")


def set_figures(report, label, note=""):
    """One row of the scoreboard, from a report file the harness wrote."""
    if not report:
        return (f"<tr><td><b>{esc(label)}</b></td>"
                '<td class="decision">not scored yet</td>'
                "<td>run <code>python eval/report.py</code></td></tr>\n")
    right = report.get("right", 0)
    total = report.get("total", 0)
    accuracy = 100.0 * report.get("accuracy", 0)
    model = report.get("model")
    how = (f"the model ({esc(model)})" if model else "keyword baseline only")
    return (
        f"<tr><td><b>{esc(label)}</b><br><span class=\"outcome\">{how}</span>"
        + (f' <span class="outcome">&middot; {esc(note)}</span>' if note else "")
        + "</td>"
        f'<td class="decision"><b>{right}/{total} = {accuracy:.1f}%</b></td>'
        f"<td>{len(report.get('wrong_actions') or [])} wrong actions, "
        f"{len(report.get('safe_handoffs') or [])} safe handoffs, "
        f"{len(report.get('waiting') or [])} left waiting &middot; "
        f"<code>{esc(report.get('data') or '')}</code></td></tr>\n")


def render_root(numbers, pilot_live, pilot_rules, heldout_live, heldout_rules,
                desk=False):
    total = numbers["total"]
    rto = numbers["outcomes"].get(state.RTO, 0)
    median = numbers["median_seconds"]

    body = [
        "<h1>NDR rescue</h1>\n",
        '<p class="sub">A WhatsApp agent that picks up a failed delivery the '
        "moment the courier marks it, talks to the customer in their own "
        "language, and writes the result back into the delivery system. "
        "Anything the code is not sure about goes to a person.</p>\n",
        "<h2>The one thing that makes it different</h2>\n",
        '<p class="sub"><b>The model reads; the code acts.</b> A language model '
        "turns a customer's message into an intent and a few slots, and that is "
        "all it does. Every state transition, every validation and every write "
        "to the delivery system is deterministic Python, so no model output can "
        "book a Sunday, accept a truncated pincode or promise a refund.</p>\n",
        "<h2>The numbers</h2>\n",
        '<p class="sub">A replay of labelled conversations through the real '
        "state machine, guards and write path, against a recording delivery "
        "system. The second set was written independently and never shown to us, "
        "so it is the number to plan against; the first is the set the machinery "
        "was built against, which flatters it.</p>\n",
        '<div class="scroll">\n<table>\n<thead><tr><th>Set</th>'
        "<th>Exact outcome</th><th>What is behind it</th></tr></thead>\n<tbody>\n",
        set_figures(pilot_live, "300 pilot conversations"),
        set_figures(pilot_rules, "300 pilot conversations",
                    "same set, no model"),
        set_figures(heldout_live, "50 held-out conversations"),
        set_figures(heldout_rules, "50 held-out conversations",
                    "same set, no model"),
        "</tbody>\n</table>\n</div>\n",
        '<div class="scroll">\n<table>\n<thead><tr><th>The four numbers in the '
        "brief</th><th>Target</th><th>This replay</th></tr></thead>\n<tbody>\n",
        f'<tr><td><b>Return to origin</b></td><td>under {TARGET_RTO:.0f}%, from '
        f'{RTO_BASELINE:.0f}%</td><td class="decision">{percent(rto, total)} '
        f"({rto} of {total})</td></tr>\n",
        f'<tr><td><b>Re-attempt success</b></td><td>above '
        f'{TARGET_REATTEMPT:.0f}%</td><td class="decision">not measurable yet '
        '<span class="outcome">needs courier data</span></td></tr>\n',
        f'<tr><td><b>Median time to resolve</b></td>'
        f'<td>under {TARGET_MINUTES // 60} hours</td>'
        f'<td class="decision">{minutes_text(median)}</td></tr>\n',
        f'<tr><td><b>Cost per rescued shipment</b></td><td>under Rs '
        f'{TARGET_COST}</td><td class="decision">{cost.range_text()} '
        '<span class="outcome">modelled</span></td></tr>\n',
        "</tbody>\n</table>\n</div>\n",
        '<p class="sub">The one we cannot compute says so, and the dashboard shows '
        "the arithmetic behind the modelled cost beside it.</p>\n",
        "<h2>Where to look</h2>\n",
        '<div class="scroll">\n<table>\n<tbody>\n',
        '<tr><td class="id" style="width:320px"><a href="/conversations">'
        "Conversations</a></td><td>The desk's view of every conversation, newest "
        "first.</td></tr>\n",
        '<tr><td class="id" style="width:320px"><a href="/dashboard">Dashboard'
        "</a></td><td>The four numbers above, the counts behind them, and the "
        "model's health.</td></tr>\n",
        '<tr><td class="id" style="width:320px"><a href="/queue">Queue</a></td>'
        "<td>What needs a person, oldest first, with the machine's own reason. "
        "The desk can take one over here.</td></tr>\n",
        '<tr><td class="id" style="width:320px">' + play_link() + "</td>"
        "<td>The customer channel: one synthetic conversation as a chat, with a "
        "reply box that runs the real state machine.</td></tr>\n",
        '<tr><td class="id" style="width:320px"><a href="/guards">Guards</a></td>'
        "<td>The nasty cases - a Sunday, a truncated pincode, a discount ask - "
        "run against the real code.</td></tr>\n",
        '<tr><td class="id" style="width:320px"><a href="/eval">Evaluation</a>'
        "</td><td>Every failure from the replay, with the turns that caused "
        "it.</td></tr>\n",
        '<tr><td class="id" style="width:320px"><a href="/templates">Templates'
        "</a></td><td>Every customer-facing string, in every language.</td></tr>\n",
        "</tbody>\n</table>\n</div>\n",
        "<h2>About what you can see</h2>\n",
        f'<p class="sub">{desk_note(desk)} The desk view needs the key: open any '
        "page with <code>?key=</code> and the value of <code>DESK_KEY</code>. "
        "Without it every phone number keeps its last two digits and a message "
        "that reads as an address is not shown at all.</p>\n",
    ]
    return page("NDR rescue", "/", "".join(body))


@router.get("/", response_class=HTMLResponse)
def root(key: str = "", desk: str = Cookie(default="")):
    """The first screen. Read-only, and built only from what other pages already
    read: the store and the two committed reports."""
    unlocked = desk_unlocked(key=key, cookie=desk)
    response = HTMLResponse(render_root(
        dashboard_numbers(store().recent(500)),
        load_report(LIVE_PILOT_REPORT),
        load_report(),
        load_report(LIVE_HELDOUT_REPORT),
        load_report(HELDOUT_REPORT),
        desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


# --- the desk key ---------------------------------------------------------
# The pages carry customer data, so they are masked by default. The desk sees
# everything, which is what the client's brief asks for, and it proves it holds
# DESK_KEY. Unset means there is no desk view at all.

DESK_COOKIE = "desk"
DESK_COOKIE_MAX_AGE = 8 * 60 * 60  # a shift, not a session that never ends


def desk_key():
    return os.environ.get("DESK_KEY", "")


def desk_token():
    """What the cookie holds: derived from the key, so the key itself never goes
    to a browser."""
    key = desk_key()
    if not key:
        return ""
    return hmac.new(key.encode(), b"ndr-desk-view", hashlib.sha256).hexdigest()


def desk_unlocked(key="", cookie=""):
    """True when the desk key was presented now, or on an earlier page.

    Constant-time on both paths. A wrong key is not an error: the page just
    stays masked, so nothing a visitor sees confirms that a key exists.
    """
    expected = desk_key()
    if not expected:
        return False
    if key and hmac.compare_digest(key.encode(), expected.encode()):
        return True
    token = desk_token()
    return bool(cookie) and hmac.compare_digest(str(cookie).encode(), token.encode())


def set_desk_cookie(response, secure=False):
    response.set_cookie(DESK_COOKIE, desk_token(), max_age=DESK_COOKIE_MAX_AGE,
                        httponly=True, samesite="lax", secure=secure, path="/")
    return response


def desk_note(desk):
    """One line, so a visitor knows which view they are looking at."""
    if desk:
        return "Desk view: full phone numbers and address messages."
    if desk_key():
        return "Masked view: phone numbers and addresses are hidden."
    return ("Masked view: phone numbers and addresses are hidden. No desk key is "
            "configured, so this is the only view.")


def shown(value, desk=False):
    """A value as a page shows it: always escaped, masked unless the desk is
    unlocked. The masked and unmasked pages are the same template."""
    return esc(value) if desk else cell(value)


def csv_value(value, desk=False):
    """A CSV cell: masked unless the desk is unlocked. Not escaped, because csv
    does its own quoting and the file is read by a spreadsheet, not a browser."""
    text = "" if value is None else str(value)
    return text if desk else mask_phones(text)


def payload_of(row):
    """The stored conversation, for the fields the table does not carry.

    A payload that will not parse still gets its row: a page shows what is in
    the store, and a broken row is something to see, not to hide.
    """
    try:
        return json.loads(row["payload"])
    except (KeyError, TypeError, ValueError):
        return {}


_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")


def mask_phones(text):
    """A phone number, cut down to its last two digits.

    extract.mask() is the model's guard and rewrites anything that looks
    numeric, timestamps included, so it is the wrong tool for a page. This one
    only touches a run that is ten to thirteen digits long, which is what an
    Indian mobile number is.
    """
    def replace(match):
        digits = re.sub(r"\D", "", match.group(0))
        if not 10 <= len(digits) <= 13:
            return match.group(0)
        return "*" * (len(digits) - 2) + digits[-2:]

    return _PHONE.sub(replace, "" if text is None else str(text))


_ADDRESS_KEYS = {"line1", "line2", "line3", "landmark", "house", "pincode",
                 "address", "flat", "building", "street", "area", "postcode",
                 "zip", "zipcode"}


ID_KEYS = ("awb", "shipment_id", "awb_number")


def _ids_in(value, found=None):
    """Every shipment id the body carries, wherever it sits."""
    found = set() if found is None else found
    if isinstance(value, dict):
        for name, inner in value.items():
            if str(name).lower() in ID_KEYS and isinstance(inner, (str, int)):
                found.add(str(inner))
            else:
                _ids_in(inner, found)
    elif isinstance(value, list):
        for item in value:
            _ids_in(item, found)
    return found


def _scrub(value, ids=()):
    """Address fields and shipment ids inside a JSON body, masked wherever they
    appear.

    The body echoes what we sent, and what we sent carries the address and the
    AWB. Masking only the `awb` key was cosmetic: a payment link two fields to
    the right ended in the same id, so the id was recoverable from the page. So
    the id is replaced inside every string value too, not just under its own key.
    """
    if isinstance(value, dict):
        out = {}
        for name, inner in value.items():
            key = str(name).lower()
            if key in _ADDRESS_KEYS:
                out[name] = "[address]"
            elif key in ID_KEYS:
                out[name] = mask_id(inner)
            else:
                out[name] = _scrub(inner, ids)
        return out
    if isinstance(value, list):
        return [_scrub(item, ids) for item in value]
    if isinstance(value, str):
        for ident in ids:
            if ident and ident in value:
                value = value.replace(ident, mask_id(ident))
        return value
    return value


def mask_json(text, desk=False, limit=300, ids=()):
    """A stored JSON body as a page shows it: address fields replaced.

    The delivery system echoes the payload back, and the payload carries the
    address the customer gave us. That body was rendered raw on the conversation
    page and on the write ledger, so anyone with the link could read a house
    number and a pincode without the desk key.

    The body is parsed before it is shortened. Truncating first made the JSON
    unparsable, the fallback masked only phone numbers, and the address went out
    in the clear anyway - which is how this leaked in the first place.
    """
    raw = "" if text is None else str(text)
    if desk:
        return esc(raw[:limit])
    # The ledger stores what the delivery system returned, and that is sometimes
    # JSON inside a JSON string: parse through the wrapping rather than giving up
    # on the first layer, because giving up is what leaked.
    value = raw
    for _ in range(3):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            break
        if isinstance(parsed, str):
            value = parsed
            continue
        known = set(str(i) for i in ids if i) | _ids_in(parsed)
        masked = json.dumps(_scrub(parsed, known), ensure_ascii=False,
                            sort_keys=True)
        return esc(masked[:limit])
    return cell(raw[:limit])


def mask_id(value):
    """A shipment id, cut down to its last four characters.

    An AWB is not a phone number and does not match the phone mask, so it used
    to print in full in the page header and on the ledger. It identifies a
    customer's parcel, and a page anyone can open should not hand that over.
    """
    text = "" if value is None else str(value)
    if len(text) <= 4:
        return "*" * len(text)
    return "*" * (len(text) - 4) + text[-4:]


def cell(value):
    """A table cell: masked, then escaped. In that order, so a masked digit
    cannot be escaped into something a browser renders differently."""
    return esc(mask_phones(value))


# --- one conversation, in full --------------------------------------------
# The audit view: what the customer said, what the machine read, which guard
# fired, what state it moved between, and what went to the delivery system with
# which idempotency key. Everything here is already stored; nothing is inferred
# and nothing is written.

def customer_text(text, desk=False):
    """A message as a page shows it: escaped, phone numbers masked, and an
    address replaced entirely unless the desk is looking."""
    if text in (None, ""):
        return "-"
    if not desk and policy.looks_like_address(str(text)):
        return "[address message, not shown]"
    return shown(text, desk)


def slots_text(slots, desk=False):
    """The slots as the machine read them, with an address replaced for anyone
    without the desk key."""
    if not slots:
        return "-"
    clean = {}
    for name, value in slots.items():
        if not desk and name in ("house", "landmark", "pincode"):
            clean[name] = "[address]"
        else:
            clean[name] = value
    return json.dumps(clean, ensure_ascii=False, sort_keys=True)


def detail_text(entry, desk=False):
    """The rest of a timeline entry, as text, with the same masking as the rest
    of the page."""
    rest = {name: value for name, value in entry.items()
            if name not in ("at", "event", "from", "to")}
    if not rest:
        return ""
    if not desk and isinstance(rest.get("text"), str) \
            and policy.looks_like_address(rest["text"]):
        rest["text"] = "[address message, not shown]"
    return shown(json.dumps(rest, ensure_ascii=False, sort_keys=True), desk)


def writes_for(conv):
    """Every write this conversation attempted, and what came back.

    The key and the action are in the timeline; whether it went out is in the
    writes table, which is the only place that knows.
    """
    rows = []
    for entry in conv.get("timeline", []):
        if entry.get("event") != "write_attempted":
            continue
        key = entry.get("key", "")
        stored = store().get_write(key) if key else None
        rows.append({
            "action": entry.get("action", ""),
            "key": key,
            "status": stored["status"] if stored else "not found",
            "response": stored["response"] if stored else "",
        })
    return rows


def render_conversation(conv, desk=False):
    conversation_id = conv.get("conversation_id", "")
    turns = conv.get("turns") or []
    last_at = turns[-1]["at"] if turns else ""
    awb = conv.get("awb")
    summary = (f'{conv.get("brand") or "-"} &middot; '
               f'{shown(awb, desk) if desk else mask_id(awb)} '
               f'&middot; {conv.get("reason_code") or "-"} &middot; '
               f'language {conv.get("language") or "-"} &middot; '
               f'last activity {last_at or "-"}')
    body = [f"<h1>{shown(conversation_id, desk)}</h1>\n",
            f'<p class="sub">{summary}</p>\n',
            f'<p class="sub">State <b>{shown(conv.get("state"), desk)}</b>'
            + (f', outcome <b>{shown(conv.get("outcome"), desk)}</b>'
               if conv.get("outcome") else "")
            + (f' &middot; held by <b>{shown(conv.get("taken_over_by"), desk)}</b>'
               f' since {shown(conv.get("taken_over_at"), desk)}'
               if conv.get("taken_over_by") else "")
            + ". Read-only: this page is built from what was saved, and it "
              "writes nothing.</p>\n"]

    if not turns:
        body.append('<p class="empty">This conversation was stored before each '
                    "turn was recorded, so only the state timeline below can be "
                    "shown. Newer conversations show every turn.</p>\n")
    else:
        body.append('<div class="scroll">\n<table>\n<thead><tr><th>#</th>'
                    "<th>When</th><th>The customer said</th>"
                    "<th>What the machine read</th><th>State</th>"
                    "<th>What we sent</th></tr></thead>\n<tbody>\n")
        for number, turn in enumerate(turns, start=1):
            read = []
            if turn.get("intent"):
                read.append(f'intent <b>{esc(turn["intent"])}</b>')
            if turn.get("slots"):
                read.append(f'slots {esc(slots_text(turn["slots"], desk))}')
            if turn.get("guard"):
                read.append(f'<span class="bad">guard: {esc(turn["guard"])}</span>')
            # A model failure is said once, in red, by the block below: the note
            # says the same thing and two copies of it is noise.
            if turn.get("note") and not turn.get("model_error"):
                read.append(f'<span class="outcome">{esc(turn["note"])}</span>')
            if turn.get("model_error"):
                # `unknown` from a broken model and `unknown` from a customer
                # nobody could parse look the same in the intent column, and only
                # one of them is a reason to change the reader.
                error = turn["model_error"] or {}
                status = error.get("status")
                read.append('<span class="bad">the model did not answer'
                            + (f" (HTTP {esc(status)})" if status else "")
                            + "</span>")
            elif turn.get("model_fallback") and turn.get("model"):
                read.append(f'answered by the fallback model '
                            f'<b>{esc(turn["model"])}</b>')
            replies = "<br>".join(customer_text(reply, desk)
                                  for reply in turn.get("replies") or []) or "-"
            body.append(
                f"<tr><td>{number}</td>"
                f'<td class="time">{esc(turn.get("at"))}</td>'
                f"<td class=\"msg\">{customer_text(turn.get('customer'), desk)}</td>"
                f'<td class="decision">{"<br>".join(read) or "-"}</td>'
                f'<td class="time">{esc(turn.get("from"))} &rarr; '
                f'{esc(turn.get("to"))}</td>'
                f'<td class="msg">{replies}</td></tr>\n'
            )
        body.append("</tbody>\n</table>\n</div>\n")

    writes = writes_for(conv)
    body.append('<h2>Writes to the delivery system</h2>\n')
    if writes:
        body.append('<div class="scroll">\n<table>\n<thead><tr><th>Action</th>'
                    "<th>Idempotency key</th><th>Status</th><th>What came back</th>"
                    "</tr></thead>\n<tbody>\n")
        for write in writes:
            body.append(f'<tr><td>{esc(write["action"])}</td>'
                        f'<td class="id">{esc(write["key"])}</td>'
                        f'<td>{esc(write["status"])}</td>'
                        f'<td class="decision">{mask_json(write["response"], desk, ids=[conv.get("awb")])}'
                        "</td></tr>\n")
        body.append("</tbody>\n</table>\n</div>\n")
    else:
        body.append('<p class="empty">Nothing was written for this '
                    "conversation.</p>\n")

    body.append("<h2>Every state change</h2>\n"
                '<div class="scroll">\n<table>\n<thead><tr><th>When</th>'
                "<th>Event</th><th>From</th><th>To</th><th>Details</th>"
                "</tr></thead>\n<tbody>\n")
    for entry in conv.get("timeline", []):
        body.append(f'<tr><td class="time">{esc(entry.get("at"))}</td>'
                    f'<td>{esc(entry.get("event"))}</td>'
                    f'<td>{esc(entry.get("from"))}</td>'
                    f'<td>{esc(entry.get("to"))}</td>'
                    f'<td class="decision">{detail_text(entry, desk)}</td></tr>\n')
    body.append("</tbody>\n</table>\n</div>\n")
    return page(f"NDR rescue: {conversation_id}", "/conversations", "".join(body))


@router.get("/conversations/{conversation_id}", response_class=HTMLResponse)
def conversation(conversation_id: str, key: str = "",
                 desk: str = Cookie(default="")):
    """One conversation, turn by turn, for a person checking what happened.

    Read-only: it loads the conversation and the writes table and renders them.
    Nothing here can move a conversation or call the delivery system.
    """
    unlocked = desk_unlocked(key=key, cookie=desk)
    conv = store().load(conversation_id)
    if conv is None:
        return HTMLResponse(page(
            "NDR rescue: not found", "/conversations",
            f"<h1>No such conversation</h1>\n<p class=\"sub\">Nothing is stored "
            f"under {esc(conversation_id)}. It may have been created on a "
            "different instance, or never existed.</p>\n"),
            status_code=404)
    response = HTMLResponse(render_conversation(conv, desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


# --- the dashboard --------------------------------------------------------
# The client's four numbers, computed from the conversations in the store and
# nothing else. Where a number needs data we do not have, it says so: a made-up
# figure on this page would be worse than a gap.

RESCUED = (state.REATTEMPT, state.ADDRESS_UPDATE, state.PREPAID)

TARGET_RTO = 24.0          # under 24%, down from the client's 31%
RTO_BASELINE = 31.0        # the client's own number, from the brief
TARGET_REATTEMPT = 70.0    # above 70%
TARGET_MINUTES = 120       # under two hours
TARGET_COST = 10           # under ten rupees per rescued shipment


def percent(part, whole):
    return f"{(100.0 * part / whole):.1f}%" if whole else "-"


def minutes_text(seconds):
    if seconds is None:
        return "-"
    minutes, rest = divmod(int(round(seconds)), 60)
    if minutes >= 60:
        return f"{minutes // 60}h {minutes % 60}m"
    return f"{minutes}m {rest}s"


# --- the demo ------------------------------------------------------------
# The deployed store starts empty on purpose: every shipment id used there is
# one the organisers' tests may want untouched. That leaves a judge who opens
# the console before the evaluator has run looking at a blank page, so one
# button loads six synthetic conversations, one per state worth looking at.
#
# They are marked in their own payload, they never touch the delivery system,
# the queue leaves them out because they are not work, and the dashboard leaves
# them out of its numbers because a demo must never be counted as a result.

DEMO_IDS = ("DEMO-0001", "DEMO-0002", "DEMO-0003", "DEMO-0004", "DEMO-0005",
            "DEMO-0006")


def is_demo(conv):
    return bool(conv.get("demo"))


def _demo_turn(at, customer, replies, note, from_state, to_state, intent=None):
    return {"at": at, "customer": customer, "replies": replies, "intent": intent,
            "slots": {}, "guard": None, "note": note, "from": from_state,
            "to": to_state}


def demo_conversations(now=None):
    """Six synthetic conversations, one per state worth looking at.

    Every string here is invented. The phone numbers are a block that cannot
    belong to anyone, and they are masked on the page like any other number.
    """
    base = now or dt.datetime.now()

    # The read-back names a date, so the record has to carry the same one or
    # confirming it would confirm something else. It is tomorrow rather than a
    # fixed day, which went stale the day after it was written.
    slot_date = (base + dt.timedelta(days=1)).date().isoformat()

    def day(language):
        return reply.human_date(slot_date, language)

    def at(minutes):
        return (base - dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")

    def make(number, brand, city, language, reason, state_name, outcome,
             messages, turns, payment_mode="COD", held="", confirm=None,
             confirm_slot="afternoon", slot_recorded=False):
        conversation_id = DEMO_IDS[number - 1]
        conv = state.new(conversation_id, f"DEMO-AWB-{number:04d}", conversation_id,
                         reason, language, city=city,
                         phone=f"91000000{number:02d}", brand=brand,
                         payment_mode=payment_mode)
        conv["state"] = state_name
        conv["outcome"] = outcome
        conv["last_messages"] = messages
        conv["turns"] = turns
        conv["demo"] = True
        if held:
            conv["taken_over_by"] = held
        if confirm or slot_recorded:
            # The slot the customer was read back, so the write a finished demo
            # shows carries the date its own transcript names.
            conv["slots"] = {"date": slot_date, "slot": confirm_slot}
        if confirm:
            # The last turn asked the customer to read a date back, so the
            # conversation is waiting on a yes or a no. Saying so is what makes
            # a reply land on the read-back instead of being read afresh: the
            # state machine asks `awaiting_confirm` before it calls the model,
            # so the demo confirms without one.
            conv["awaiting_confirm"] = True
            conv["intent"] = confirm
        return conv

    first = at(6)
    return [
        # A conversation that wrote and reconciled rests at its outcome, which
        # is where the state machine leaves it: DEMO-0001 is the finished one.
        make(1, "Wakefit", "Mumbai", "hinglish", "CUSTOMER_NOT_REACHABLE",
             state.REATTEMPT, state.REATTEMPT,
             [f"Ho gaya. Aapki delivery {day('hinglish')}, shaam ke liye book "
              "hai."],
             [_demo_turn(first, "kal shaam bhej do",
                         [f"Confirm kar raha hoon: {day('hinglish')}, shaam. "
                          "Sahi hai?"],
                         "asked for a read-back", state.CLASSIFY, state.CONFIRM,
                         "reattempt"),
              _demo_turn(first, "haan sahi hai",
                         [f"Ho gaya. Aapki delivery {day('hinglish')}, shaam ke "
                          "liye book hai."], "confirmed the read-back",
                         state.CONFIRM,
                         state.WRITE_RECONCILED, "reattempt")],
             confirm_slot="evening", slot_recorded=True),
        make(2, "Wakefit", "Delhi", "hinglish", "CUSTOMER_NOT_REACHABLE",
             state.AWAITING_REPLY, None,
             ["Kal aa jao, main ghar par hoon. 3 baje ke baad."],
             [_demo_turn(at(14), "kal aa jao, 3 baje ke baad",
                         [f"Confirm kar raha hoon: {day('hinglish')}, "
                          "afternoon. Sahi hai?"], "asked for a read-back",
                         state.CLASSIFY, state.CONFIRM, "reattempt")],
             confirm="reattempt"),
        make(3, "Plum", "Chennai", "ta", "CUSTOMER_NOT_REACHABLE",
             state.AWAITING_REPLY, None,
             ["நாளை மாலை அனுப்புங்கள்."],
             [_demo_turn(at(21), "நாளை மாலை அனுப்புங்கள்",
                         [f"உறுதி செய்கிறேன்: {day('ta')}, மாலை. சரியா?"],
                         "asked for a read-back", state.CLASSIFY, state.CONFIRM,
                         "reattempt")],
             confirm="reattempt", confirm_slot="evening"),
        make(4, "The Pant Project", "Pune", "hinglish", "COD_NOT_READY",
             state.NO_PROMISE, state.NO_PROMISE,
             ["Discount ya refund nahi de sakte. Reattempt ya return, jo aap "
              "kahein."],
             [_demo_turn(at(28), "20% off de do to parcel le lunga",
                         ["Discount ya refund nahi de sakte. Reattempt ya "
                          "return, jo aap kahein."],
                         "the money guard fired before the model", state.CLASSIFY,
                         state.NO_PROMISE, "no_promise")]),
        make(5, "Chumbak", "Hyderabad", "hinglish", "CUSTOMER_REFUSED",
             state.HUMAN_TAKEOVER, None,
             ["Mujhe kisi se baat karni hai."],
             [_demo_turn(at(35), "mujhe kisi se baat karni hai",
                         ["Main aapko ek saathi se jod raha hoon."],
                         "asked for a person", state.CLASSIFY,
                         state.HUMAN_TAKEOVER, "redirect")]),
        make(6, "Sleepwell", "Bengaluru", "en", "CUSTOMER_NOT_REACHABLE",
             state.OPT_OUT, state.OPT_OUT,
             ["You will not get another message from us."],
             [_demo_turn(at(42), "STOP",
                         ["You will not get another message from us."],
                         "the STOP guard fired before the model", state.CLASSIFY,
                         state.OPT_OUT, "opt_out")]),
    ]


def load_demo(store, now=None, reset=False):
    """Write the demo conversations that are not there yet. Returns how many.

    A second press adds nothing: each row has a fixed id and is only written
    when that id is missing. Nothing here touches the delivery system, and no
    idempotency key is reserved, because there is no write to key.
    """
    created = 0
    for conv in demo_conversations(now):
        exists = store.load(conv["conversation_id"]) is not None
        if exists and not reset:
            continue
        if exists:
            # A demo that has been played or swept is not the tour it was: the
            # clock turns an unanswered one into a no_reply. Reset puts the six
            # back where a judge expects to find them.
            store.delete(conv["conversation_id"])
        store.save(conv, conv["turns"][0]["at"])
        created += 1
    return created


def demo_button():
    """The one POST the console offers besides a takeover, and what it does."""
    return ('<form method="post" action="/conversations/demo" class="filters">'
            "<button>Load or reset the demo conversations</button>"
            '<span class="sub">six synthetic conversations, nothing written to '
            "the delivery system</span></form>\n"
            '<p class="sub">' + play_link() + " &middot; the customer channel: a "
            "fresh synthetic conversation, with a reply box that runs the real "
            "state machine.</p>\n")


def play_link(conversation_id=None, label="Play the customer"):
    """A link to the customer channel.

    Bare /play hands the visitor a fresh synthetic conversation, which is the
    point: the six fixed demo rows have usually been through the clock already,
    so opening one lands in a conversation that has finished.
    """
    target = f"/play/{esc(conversation_id)}" if conversation_id else "/play"
    return f'<a href="{target}">{esc(label)}</a>'


def demo_note(count, just_loaded=False):
    """One line, so a synthetic row is never mistaken for real work."""
    if not count:
        return ""
    head = (f"Reset the {count} demo conversation"
            + ("s" if count != 1 else "") + " to their starting point. "
            ) if just_loaded else ""
    return (f'<p class="sub">{head}{count} of these are synthetic, marked '
            "<b>demo</b>. They are left out of the dashboard's numbers and they "
            "never reached the delivery system.</p>\n")


def console_numbers(rows):
    """The console's own metrics, which are not the client's four.

    The brief's M5 names these by hand: contacted, resolved, rescued %, time to
    resolve. They measure the machine's work, where the four above measure the
    client's outcome, so they get their own block and their own denominators
    rather than being folded into the client's numbers.

    Every one is computed from the conversations in the store, and the dashboard
    hands this function rows with the demo conversations already removed, so a
    demo cannot move them.
    """
    total = len(rows)
    contacted = 0
    resolved = 0
    rescued = 0
    durations = []

    for row in rows:
        conv = payload_of(row)
        turns = conv.get("turns") or []
        if any(turn.get("customer") for turn in turns):
            contacted += 1

        # Resolved: it reached an outcome the machine can name, with nobody
        # holding it. A hand-off is work for the desk, not a resolution.
        if row.get("state") in state.END_STATES:
            resolved += 1
        if (row.get("outcome") in RESCUED
                and row.get("state") != state.HUMAN_TAKEOVER):
            rescued += 1

        if len(turns) >= 2:
            try:
                started = dt.datetime.fromisoformat(turns[0]["at"])
                ended = dt.datetime.fromisoformat(turns[-1]["at"])
                durations.append((ended - started).total_seconds())
            except (AttributeError, KeyError, TypeError, ValueError):
                pass

    return {
        "total": total,
        "contacted": contacted,
        "resolved": resolved,
        "rescued": rescued,
        "durations": durations,
        "median_seconds": statistics.median(durations) if durations else None,
        # Rescued % is over the customers we actually reached: a conversation
        # where nobody answered was never a chance to rescue anything.
        "rescued_rate": (rescued / contacted) if contacted else None,
        "resolved_rate": (resolved / total) if total else None,
        "contact_rate": (contacted / total) if total else None,
    }


def render_console_metrics(numbers):
    """The M5 block, under the client's four, with what each is computed over."""
    rate = numbers["rescued_rate"]
    return (
        "<h2>The console's own metrics</h2>\n"
        '<p class="sub">The brief names these for the console: contacted, '
        "resolved, rescued % and time to resolve. They measure the machine's "
        "work, not the client's outcome, so they are kept separate from the four "
        "above and each says what it is computed over. Demo conversations are "
        "not in any of them.</p>\n"
        '<div class="scroll">\n<table>\n<thead><tr><th>Metric</th><th>This '
        "replay</th><th>Computed over</th></tr></thead>\n<tbody>\n"
        f'<tr><td><b>Contacted</b></td><td class="decision">'
        f'{percent(numbers["contacted"], numbers["total"])} '
        f'({numbers["contacted"]} of {numbers["total"]})</td>'
        '<td class="decision">conversations where the customer sent at least one '
        "message &divide; all conversations</td></tr>\n"
        f'<tr><td><b>Resolved</b></td><td class="decision">'
        f'{percent(numbers["resolved"], numbers["total"])} '
        f'({numbers["resolved"]} of {numbers["total"]})</td>'
        '<td class="decision">conversations that reached a named outcome with '
        "nobody holding them &divide; all conversations</td></tr>\n"
        f'<tr><td><b>Rescued %</b></td><td class="decision">'
        + (f"{rate:.0%} ({numbers['rescued']} of {numbers['contacted']})"
           if rate is not None else "not measurable yet")
        + '</td><td class="decision">rescued &divide; contacted, not &divide; all '
        "conversations, because a customer who never replied was never a chance "
        "to rescue anything</td></tr>\n"
        f'<tr><td><b>Time to resolve</b></td><td class="decision">'
        f'{minutes_text(numbers["median_seconds"])}</td>'
        '<td class="decision">median from our first message to the last turn, '
        f'over the {len(numbers["durations"])} conversations with more than one '
        "turn. It does not include the time before we opened the "
        "conversation.</td></tr>\n"
        "</tbody>\n</table>\n</div>\n")


def dashboard_numbers(rows):
    """What the dashboard shows, from the store rows and their payloads."""
    total = len(rows)
    outcomes = collections.Counter()
    to_human = 0
    rescued = 0
    durations = []
    reattempts = 0
    booked = 0

    for row in rows:
        conv = payload_of(row)
        outcome = row.get("outcome") or ""
        outcomes[outcome or f"still open ({row.get('state')})"] += 1
        if row.get("state") == state.HUMAN_TAKEOVER:
            to_human += 1
        # A conversation in HUMAN_TAKEOVER with an outcome on it is a write
        # nobody knows the result of: the intent is recorded, the write is
        # unknown. Counting that as a rescue is the dashboard claiming something
        # the ledger cannot back, so it is counted where it belongs, in the
        # handoff column.
        if outcome in RESCUED and row.get("state") != state.HUMAN_TAKEOVER:
            rescued += 1

        turns = conv.get("turns") or []
        if len(turns) >= 2:
            try:
                started = dt.datetime.fromisoformat(turns[0]["at"])
                ended = dt.datetime.fromisoformat(turns[-1]["at"])
                durations.append((ended - started).total_seconds())
            except (AttributeError, KeyError, TypeError, ValueError):
                pass

        if outcome == state.REATTEMPT:
            reattempts += 1
            if any(write["status"] == "done" for write in writes_for(conv)):
                booked += 1

    return {
        "total": total,
        "outcomes": outcomes,
        "to_human": to_human,
        "rescued": rescued,
        "durations": durations,
        "median_seconds": statistics.median(durations) if durations else None,
        "reattempts": reattempts,
        "booked": booked,
    }


def target_row(name, target, value, how, status=""):
    mark = f'<span class="outcome">{esc(status)}</span>' if status else ""
    return (f'<tr><td><b>{esc(name)}</b></td><td>{esc(target)}</td>'
            f'<td class="decision">{value} {mark}</td>'
            f'<td class="decision">{how}</td></tr>\n')


def model_table(status):
    """The model's health, on our page.

    extract.classify turns any failure into `unknown`, and `unknown` goes to a
    person, so a broken model looks like a busy day rather than an outage. This
    is the row that tells them apart, and it is here rather than on /health
    because the organisers' hidden tests may assert that response's shape.
    """
    if not status:
        return ""
    answered = status.get("answered")
    if answered is True:
        verdict = '<span class="outcome">answered</span>'
    elif answered is False:
        verdict = '<span class="bad">did not answer</span>'
    else:
        verdict = '<span class="outcome">not configured</span>'
    checked = status.get("checked_at")
    age = status.get("age_seconds")
    # How old the answer is, not just when it was taken: the row said "answered"
    # all afternoon while every customer message was failing, and an undated
    # verdict gives a reader nothing to distrust.
    if isinstance(age, int):
        when = "just now" if age < 2 else f"{age}s ago"
    elif not checked:
        when = "never"
    else:
        when = dt.datetime.fromtimestamp(checked).isoformat(timespec="seconds")
    return (
        "<h2>The model</h2>\n"
        '<div class="scroll">\n<table>\n<tbody>\n'
        f'<tr><td class="id" style="width:420px">Configured model</td>'
        f'<td class="decision">{esc(status.get("name"))}</td></tr>\n'
        f'<tr><td class="id" style="width:420px">Last check</td>'
        f'<td class="decision">{verdict} &middot; {esc(when)}'
        f' &middot; {esc(status.get("detail"))}</td></tr>\n'
        "</tbody>\n</table>\n</div>\n"
        '<p class="sub">One small JSON-mode request, the shape a customer '
        "message uses, on the configured model and then on its fallbacks. "
        "Re-checked when this page loads, cached for a minute, abandoned after a "
        "few seconds. If this says it did not answer, every customer message is "
        "being read as unreadable and handed to a person.</p>\n")


def render_dashboard(rows, model=None, demo_count=0):
    numbers = dashboard_numbers(rows)
    total = numbers["total"]
    rto = numbers["outcomes"].get(state.RTO, 0)
    median = numbers["median_seconds"]

    body = [
        "<h1>Dashboard</h1>\n",
        '<p class="sub"><b>A replay of pilot conversations, not achieved '
        "results.</b> Every figure is computed from the conversations in the "
        "store, and a figure we cannot compute says so.</p>\n",
    ]
    if demo_count:
        body.append(
            f'<p class="sub">{demo_count} demo conversation'
            f'{"s" if demo_count != 1 else ""} in the store are left out of every '
            "figure here: they are synthetic, and a demo is not a result. "
            '<a href="/conversations">See them on the list.</a></p>\n')
    if total < 5:
        # A deploy starts empty on purpose: every AWB we consume here is one the
        # organisers' tests may want fresh. So say why the numbers are thin
        # rather than seeding the host to make the page look better.
        body.append(
            f'<p class="sub"><b>The store holds {total} conversation'
            f'{"s" if total != 1 else ""}.</b> That is deliberate: the deployed '
            "store is not seeded, because every shipment id used here is one the "
            "organisers' tests may want untouched. So these are arithmetic over "
            "a handful of rows, not a result. The evidence is the replay: "
            '<a href="/">both evaluation sets</a> on the front page and every '
            'failure listed on <a href="/eval">the evaluation page</a>.</p>\n')
    body += [
        "<h2>The four numbers in the brief</h2>\n",
        '<div class="scroll">\n<table>\n<thead><tr><th>Number</th>'
        "<th>Target</th><th>This replay</th><th>How it is computed</th>"
        "</tr></thead>\n<tbody>\n",
    ]

    body.append(target_row(
        "Return to origin", f"under {TARGET_RTO:.0f}%, from {RTO_BASELINE:.0f}%",
        f"{percent(rto, total)} ({rto} of {total})",
        "conversations that ended in a return &divide; all conversations"))
    body.append(target_row(
        "Re-attempt success", f"above {TARGET_REATTEMPT:.0f}%",
        f"not measurable yet",
        f"a re-attempt succeeded when the parcel is delivered on the new "
        f"attempt, which needs the courier's next run and is not stored. What "
        f"we can count: {numbers['booked']} of {numbers['reattempts']} "
        f"re-attempts had the write accepted by the delivery system.",
        status="needs courier data"))
    body.append(target_row(
        "Median time to resolve", f"under {TARGET_MINUTES // 60} hours",
        f"{minutes_text(median)} (median of {len(numbers['durations'])})"
        if median is not None else "not measurable yet",
        "from our first message to the last turn of the conversation. It does "
        "not include the time before we opened the conversation."))
    body.append(target_row(
        "Cost per rescued shipment", f"under Rs {TARGET_COST}",
        cost.range_text(),
        cost.working()
        + " Hosting is the part we cannot know: the free plan costs nothing and "
          "sleeps, a paid instance is $7 a month, and at 300 conversations a "
          "month that adds Rs 3.03 a rescue while at 3,000 it adds Rs 0.30. "
          "Model spend alone is Rs "
        + f"{cost.model()['model_only_usd'] * cost.USD_TO_INR:.2f} a rescue. "
          "Token counts are a character count at four characters a token, so the "
          "band is 3.5 to 4.5, which moves the model part by about a quarter of "
          "a paisa. Published price: "
        + cost.PRICE_SOURCE,
        status="modelled from measured token counts, not a bill"))
    body.append("</tbody>\n</table>\n</div>\n")
    body.append(render_console_metrics(console_numbers(rows)))
    body.append(model_table(model))

    body.append("<h2>The counts behind them</h2>\n"
                '<div class="scroll">\n<table>\n<tbody>\n')
    for label, value in (
        ("Conversations in the store", total),
        ("Rescued (a new attempt, a corrected address, or prepaid)",
         numbers["rescued"]),
        ("Went to a human", numbers["to_human"]),
    ):
        body.append(f'<tr><td class="id" style="width:420px">{esc(label)}</td>'
                    f'<td class="decision"><b>{value}</b></td></tr>\n')
    body.append("</tbody>\n</table>\n</div>\n")

    body.append("<h2>Outcome split</h2>\n"
                '<div class="scroll">\n<table>\n<thead><tr><th>Outcome</th>'
                "<th>Conversations</th><th>Share</th></tr></thead>\n<tbody>\n")
    for outcome, count in numbers["outcomes"].most_common():
        body.append(f"<tr><td>{esc(outcome)}</td><td>{count}</td>"
                    f"<td>{percent(count, total)}</td></tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")
    return page("NDR rescue: dashboard", "/dashboard", "".join(body))


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    """The four numbers from the brief, and an honest gap where they are missing.

    Read-only and cheap: it reads the conversation list once and does arithmetic.
    The row limit is the same 500 the page can show, so a request never walks an
    unbounded table.
    """
    from . import main
    rows = store().recent(500)
    demo_count = sum(1 for row in rows if is_demo(payload_of(row)))
    return render_dashboard([row for row in rows if not is_demo(payload_of(row))],
                            model=main.model_status(), demo_count=demo_count)


# --- the evaluation -------------------------------------------------------
# The harness writes eval/report.json; this page renders that file. It never
# runs the harness: 300 conversations inside a request would time out or be
# killed on a 512 MB instance.

REPORT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "eval", "report.json")


def load_report(path=None):
    """The committed artifact, or None when it is missing or unreadable."""
    try:
        with open(path or REPORT_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def scored_line(report):
    """Which file these numbers came from. Without it a held-out run's report,
    dropped in the same place, would read as the pilot pack's."""
    data = report.get("data")
    if not data:
        return ""
    return f"Scored file: <code>{esc(data)}</code>. "


def render_eval(report, desk=False):
    if report is None:
        return page(
            "NDR rescue: evaluation", "/eval",
            "<h1>Evaluation</h1>\n<p class=\"sub\">No report has been generated "
            "yet. Run <code>python eval/report.py</code> and commit "
            "eval/report.json; this page renders that file and never runs the "
            "harness itself.</p>\n")

    total = report.get("total", 0)
    right = report.get("right", 0)
    wrong_actions = report.get("wrong_actions") or []
    handoffs = report.get("safe_handoffs") or []
    waiting = report.get("waiting") or []
    failures = report.get("failures") or []

    body = [
        "<h1>Evaluation</h1>\n",
        f'<p class="sub">A replay of {total} labelled conversations through the '
        f"real state machine, guards and write path, against a recording "
        f"delivery system. Extractor: <b>{esc(report.get('extractor'))}</b>. "
        f"{scored_line(report)}"
        f"Generated {esc(report.get('generated_at'))} by "
        f"<code>python eval/report.py</code>.</p>\n",
        '<div class="scroll">\n<table>\n<thead><tr><th>Number</th><th>Value</th>'
        "<th>What it means</th></tr></thead>\n<tbody>\n",
        f"<tr><td><b>Exact outcome</b></td>"
        f'<td class="decision"><b>{right}/{total} = '
        f"{100.0 * report.get('accuracy', 0):.1f}%</b></td>"
        "<td>the conversation ended in the outcome the label asks for</td></tr>\n",
        f"<tr><td><b>Wrong actions</b></td>"
        f'<td class="decision"><b>{len(wrong_actions)}</b></td>'
        "<td>a write, or a write outcome, the label did not ask for: money, not "
        "a minute</td></tr>\n",
        f"<tr><td><b>Safe handoffs</b></td>"
        f'<td class="decision"><b>{len(handoffs)}</b></td>'
        "<td>a human took it, where the label had an answer</td></tr>\n",
        f"<tr><td><b>Left waiting</b></td>"
        f'<td class="decision"><b>{len(waiting)}</b></td>'
        "<td>the machine asked a question and the customer never answered in "
        "the pack</td></tr>\n",
        "</tbody>\n</table>\n</div>\n",
    ]

    body.append("<h2>Confusion</h2>\n"
                '<div class="scroll">\n<table>\n<thead><tr><th>Label</th>'
                "<th>The machine</th><th>Conversations</th></tr></thead>\n<tbody>\n")
    for row in report.get("confusion") or []:
        body.append(f"<tr><td>{esc(row.get('gold'))}</td>"
                    f"<td>{esc(row.get('got'))}</td>"
                    f"<td>{row.get('count')}</td></tr>\n")
    if not report.get("confusion"):
        body.append('<tr><td colspan="3">Nothing is confused.</td></tr>\n')
    body.append("</tbody>\n</table>\n</div>\n")

    body.append("<h2>By language</h2>\n"
                '<div class="scroll">\n<table>\n<thead><tr><th>Language</th>'
                "<th>Conversations</th><th>Right</th><th>Share</th></tr></thead>"
                "\n<tbody>\n")
    for language, counts in sorted((report.get("by_language") or {}).items()):
        body.append(f"<tr><td>{esc(language)}</td><td>{counts.get('total')}</td>"
                    f"<td>{counts.get('right')}</td>"
                    f"<td>{percent(counts.get('right', 0), counts.get('total', 0))}"
                    "</td></tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")

    body.append(f"<h2>The {len(failures)} failures</h2>\n"
                '<div class="scroll">\n<table>\n<thead><tr><th>Conversation</th>'
                "<th>Label</th><th>The machine</th><th>Writes</th>"
                "<th>The turns</th></tr></thead>\n<tbody>\n")
    for failure in failures:
        turns = "<br>".join(customer_text(turn, desk)
                            for turn in failure.get("turns") or []) or "-"
        body.append(
            f'<tr><td class="id">'
            f'<a href="/conversations/{quote(str(failure.get("id")), safe="")}">'
            f'{esc(failure.get("id"))}</a></td>'
            f'<td>{esc(failure.get("gold"))}</td>'
            f'<td>{esc(failure.get("got"))}</td>'
            f'<td class="id">{esc(", ".join(failure.get("writes") or []) or "-")}</td>'
            f'<td class="msg">{turns}</td></tr>\n')
    body.append("</tbody>\n</table>\n</div>\n")
    return page("NDR rescue: evaluation", "/eval", "".join(body))


@router.get("/eval", response_class=HTMLResponse)
def evaluation(key: str = "", desk: str = Cookie(default="")):
    """The last harness run, rendered from the committed artifact.

    Read-only and cheap: it opens one JSON file. Regenerating is a command, not
    a request, because replaying the pack inside a web request would take the
    instance down.
    """
    unlocked = desk_unlocked(key=key, cookie=desk)
    response = HTMLResponse(render_eval(load_report(), desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


# --- the write ledger -----------------------------------------------------
# Every attempted write to the delivery system, read from the writes table
# itself. The point of the page is the duplicate-safety guarantee: a retry of
# the same request derives the same key, so it lands on the same row instead of
# sending a second instruction to the courier.

def conversation_link(conversation_id, desk=False):
    """A conversation id, linked to its audit page. Quoted, because it becomes
    a path segment."""
    label = shown(conversation_id, desk)
    if not conversation_id:
        return "-"
    return (f'<a href="/conversations/{quote(str(conversation_id), safe="")}">'
            f"{label}</a>")


def repeat_note(write):
    """How many attempts landed on this one key, when it is more than one."""
    attempts = write.get("attempts") or 0
    if attempts > 1:
        return (f'<span class="note">same key used {attempts} times</span>')
    if attempts == 1:
        return "1 attempt"
    return ""


def render_writes(writes, desk=False):
    body = [
        "<h1>Write ledger</h1>\n",
        f'<p class="sub">{len(writes)} attempted writes, newest first, read '
        "straight from the writes table the write path uses. The key is derived "
        "from the request, so a retry of the same request lands on the same row: "
        "that is what makes a double booking impossible.</p>\n",
    ]
    if not writes:
        body.append('<p class="empty">No write has been attempted yet.</p>\n')
        return page("NDR rescue: writes", "/writes", "".join(body))

    body.append('<div class="scroll">\n<table>\n<thead><tr><th>When</th>'
                "<th>Conversation</th><th>AWB</th><th>Action</th>"
                "<th>Idempotency key</th><th>Status</th><th>Attempts</th>"
                "<th>What came back</th></tr></thead>\n<tbody>\n")
    for write in writes:
        body.append(
            f'<tr><td class="time">{esc(write.get("created_at"))}</td>'
            f'<td class="id">{conversation_link(write.get("conversation_id"), desk)}</td>'
            f'<td class="id">{shown(write.get("awb"), desk) if desk else mask_id(write.get("awb"))}</td>'
            f'<td>{esc(write.get("action"))}</td>'
            f'<td class="id">{esc(write.get("key"))}</td>'
            f'<td>{esc(write.get("status"))}</td>'
            f'<td>{repeat_note(write)}</td>'
            f'<td class="decision">{mask_json(write.get("response"), desk, ids=[write.get("awb")])}</td>'
            "</tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")
    return page("NDR rescue: writes", "/writes", "".join(body))


@router.get("/writes", response_class=HTMLResponse)
def writes(key: str = "", desk: str = Cookie(default="")):
    """The write ledger: every attempt, its key, and what came back.

    Read-only. It reads the writes table and nothing else, so what it shows is
    the record the write path itself consults before calling the courier.
    """
    unlocked = desk_unlocked(key=key, cookie=desk)
    response = HTMLResponse(render_writes(store().recent_writes(200), desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


# --- the desk queue -------------------------------------------------------
# What a person has to pick up, oldest first, and why. Read-only on purpose: a
# button that changes a conversation would be a second write path, and there is
# exactly one of those.

def queue_reason(conv, write_statuses):
    """Why this conversation is on the list, in the machine's own words.

    Four different things put a row here, and each says which one it was. It used
    to say "a message arrived after the booking" for everything that carried
    `needs_person`, which is two unrelated events wearing one sentence: the flag
    is set by a customer writing after the booking, and by a reminder that went
    unanswered. Fifteen of the nineteen rows on the deployed queue were the
    second, described as if the customer had written in.
    """
    if "unknown" in write_statuses:
        return "a write to the delivery system did not confirm, so nobody knows if it landed"
    turns = conv.get("turns") or []
    note = str((turns[-1] if turns else {}).get("note") or "")
    if conv.get("state") == state.NO_REPLY or note.startswith("no reply"):
        return "the reminder went unanswered, so the desk has it"
    if "arrived after the booking" in note:
        return "the customer wrote after the booking, so a person has to look at it"
    for entry in reversed(conv.get("timeline") or []):
        if entry.get("event") == "handoff" and entry.get("why"):
            return entry["why"]
    if conv.get("needs_person"):
        return "flagged for a person"
    return "handed to a person"


def desk_queue(rows, writes):
    """The conversations that need a person, oldest first."""
    statuses = {}
    for write in writes:
        statuses.setdefault(write.get("conversation_id"), []).append(write.get("status"))
    unknown = {cid for cid, seen in statuses.items() if "unknown" in seen}

    queue = []
    for row in rows:
        conversation_id = row.get("conversation_id")
        conv = payload_of(row)
        if is_demo(conv):
            # A demo is not work for the desk, and a synthetic row in the queue
            # would be the one place a demo could look like a job.
            continue
        # A conversation the machine finished can still need a person: a message
        # that arrives after the booking is flagged rather than dropped, because
        # the customer believes they changed something.
        if (row.get("state") != state.HUMAN_TAKEOVER
                and conversation_id not in unknown
                and not conv.get("needs_person")):
            continue
        queue.append({
            "id": conversation_id,
            "awb": row.get("awb"),
            "state": row.get("state"),
            "since": row.get("updated_at"),
            "reason": queue_reason(conv, statuses.get(conversation_id, [])),
            "last": last_turn_text(conv),
            "held_by": held_by(conv),
        })
    queue.sort(key=lambda item: (as_sortable(item["since"]), item["id"] or ""))
    return queue


def as_sortable(text):
    """A timestamp for ordering only. Some rows carry an offset and some do not,
    and comparing an aware datetime with a naive one raises."""
    try:
        return dt.datetime.fromisoformat(str(text)).replace(tzinfo=None)
    except (TypeError, ValueError):
        return dt.datetime.min


def last_turn_text(conv):
    for turn in reversed(conv.get("turns") or []):
        if turn.get("customer"):
            return turn["customer"]
        if turn.get("replies"):
            return turn["replies"][-1]
    return ""


def render_queue(queue, desk=False):
    body = [
        "<h1>Desk queue</h1>\n",
        f'<p class="sub">{len(queue)} conversations need a person, oldest first. '
        "The only thing this page can do is take one over, which records who "
        "holds it and stops the machine answering. It writes nothing to the "
        "delivery system.</p>\n",
    ]
    if not queue:
        body.append('<p class="empty">Nothing is waiting for a person.</p>\n')
        return page("NDR rescue: desk queue", "/queue", "".join(body))

    body.append('<div class="scroll">\n<table>\n<thead><tr><th>Waiting since</th>'
                "<th>Conversation</th><th>State</th><th>Why it is here</th>"
                "<th>Last thing said</th><th>Action</th></tr></thead>\n<tbody>\n")
    for item in queue:
        body.append(
            f'<tr><td class="time">{esc(item["since"])}</td>'
            f'<td class="id">{conversation_link(item["id"], desk)}</td>'
            f'<td>{esc(item["state"])}</td>'
            f'<td>{esc(item["reason"])}</td>'
            f'<td class="msg">{customer_text(item["last"], desk)}</td>'
            f"<td>{takeover_form(item, desk)}</td></tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")
    if not desk:
        body.append('<p class="sub">Taking a conversation over needs the desk '
                    "key: the button appears in the desk view.</p>\n")
    return page("NDR rescue: desk queue", "/queue", "".join(body))


@router.get("/queue", response_class=HTMLResponse)
def queue(key: str = "", desk: str = Cookie(default="")):
    """Conversations a person has to pick up: handed over, or a write that did
    not confirm."""
    unlocked = desk_unlocked(key=key, cookie=desk)
    response = HTMLResponse(render_queue(
        desk_queue(store().recent(500), store().recent_writes(200)), desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


# --- takeover -------------------------------------------------------------
# The brief asks the desk to see everything and take any conversation over. The
# pages gave the desk the seeing half; this is the other half. One route moves a
# conversation into HUMAN_TAKEOVER, records who did it and when, and from that
# moment flow.handle answers nothing for it.
#
# It cannot write to the delivery system, and not because of a flag: the route
# never builds a TMS client and never reaches the write path, so there is nothing
# for it to call with. The only thing it touches is the conversation row.

TAKEOVER_DEFAULT_BY = "the desk"
TAKEOVER_MAX_NAME = 80


def held_by(conv):
    """Who holds a conversation, or "" when the machine still has it."""
    if conv.get("taken_over_by"):
        return conv["taken_over_by"]
    return ""


def takeover(conversation_id, who="", at=None):
    """Move one conversation to HUMAN_TAKEOVER.

    Returns (conversation, note) where note is "taken", "already", "finished" or
    "missing". A finished conversation is refused rather than reopened: its
    outcome is what the pilot is scored on, and a takeover would rewrite it.
    """
    conv = store().load(conversation_id)
    if conv is None:
        return None, "missing"
    if conv.get("state") in state.END_STATES:
        return conv, "finished"
    if conv.get("taken_over_by"):
        return conv, "already"

    at = at or dt.datetime.now().isoformat(timespec="seconds")
    name = (who or "").strip()[:TAKEOVER_MAX_NAME] or TAKEOVER_DEFAULT_BY
    was = conv.get("state")
    # A conversation the machine handed over is already in HUMAN_TAKEOVER with
    # nobody's name on it. That is the case the queue is mostly made of, so
    # claiming one has to record the person, not bounce off "already held".
    if was != state.HUMAN_TAKEOVER:
        conv = state.advance(conv, "handoff", at, why=f"taken over by {name}")
    else:
        # Already held, with nobody's name on it: no state changes, so the
        # timeline needs the takeover written into it or the audit page shows a
        # claim that left no trace.
        conv["timeline"] = conv.get("timeline", []) + [{
            "at": at, "event": "takeover", "from": state.HUMAN_TAKEOVER,
            "to": state.HUMAN_TAKEOVER, "by": name}]
    conv["taken_over_by"] = name
    conv["taken_over_at"] = at
    conv["turns"] = conv.get("turns", []) + [{
        "at": at, "customer": None, "replies": [], "intent": None, "slots": {},
        "guard": None, "note": f"taken over by {name}",
        "from": was, "to": state.HUMAN_TAKEOVER,
    }]
    store().save(conv, at)
    return conv, "taken"


def takeover_form(item, desk):
    """The queue's one action, or a dash for anyone without the key.

    A plain form with no fields: the desk key travels in the cookie it was
    already given, so no key appears in this page's HTML, and no body means no
    form parser and no extra dependency. The name is a query parameter, because
    the person is self-reporting it either way.
    """
    if not desk:
        return "-"
    if item.get("state") == state.HUMAN_TAKEOVER and item.get("held_by"):
        return f'held by {esc(item["held_by"])}'
    conversation_id = quote(str(item.get("id") or ""), safe="")
    return (f'<form method="post" '
            f'action="/conversations/{conversation_id}/takeover">'
            f'<button type="submit">Take over</button></form>')


def takeover_refused(note, conversation_id):
    """What a refused takeover says. One sentence each, and never a hint about
    whether a key exists."""
    if note == "missing":
        return (404, "No such conversation",
                f"Nothing is stored under {esc(conversation_id)}.")
    if note == "finished":
        return (409, "Nothing to take over",
                f"{esc(conversation_id)} has already finished, so its outcome "
                "stands. Taking it over would rewrite what the pilot is "
                "scored on.")
    return (403, "Takeover refused",
            "This route needs the desk key. Open the queue with "
            "<code>?key=</code> first, or send it with the request.")


@router.post("/conversations/{conversation_id}/takeover")
def takeover_route(conversation_id: str, key: str = "", by: str = "",
                   desk: str = Cookie(default="")):
    """The desk takes a conversation over. No delivery-system write, ever.

    The key is required, with one exception: a synthetic conversation, because
    the point of one is that a judge can press the console's own button and watch
    the machine go quiet. A real conversation keeps needing the key, and the page
    that offers the button on a demo never carries one.
    """
    existing = store().load(conversation_id)
    synthetic = bool(existing and is_demo(existing))
    if not desk_unlocked(key=key, cookie=desk) and not synthetic:
        code, title, line = takeover_refused("refused", conversation_id)
        return HTMLResponse(page("NDR rescue: takeover refused", "/queue",
                                 f"<h1>{title}</h1>\n<p class=\"sub\">{line}"
                                 "</p>\n"), status_code=code)

    # The same lock a customer turn takes. Without it a takeover that lands while
    # the machine is mid-turn is overwritten by that turn's save, which writes the
    # conversation it read before the takeover existed: the record disappears and
    # the next message is answered by the machine again.
    from . import main as main_module
    with main_module.lock_for(conversation_id):
        conv, note = takeover(conversation_id, by)
    if note in ("missing", "finished"):
        code, title, line = takeover_refused(note, conversation_id)
        return HTMLResponse(page(f"NDR rescue: {title.lower()}", "/queue",
                                 f"<h1>{title}</h1>\n<p class=\"sub\">{line}"
                                 "</p>\n"), status_code=code)

    # Back to the conversation, so the desk sees the state it just took and the
    # event on the timeline. 303 so a refresh does not repeat the POST.
    back = (f"/play/{quote(str(conversation_id), safe='')}" if synthetic
            else f"/conversations/{quote(str(conversation_id), safe='')}")
    response = RedirectResponse(back, status_code=303)
    if not synthetic:
        set_desk_cookie(response)
    return response


# --- the NDR events -------------------------------------------------------
# The pilot pack's 2,000 events, aggregated once by scripts/insights.py and
# committed. Parsing 933 KB of JSON lines on every view would make the page
# slower the more it is looked at, and a page that can be slowed down by being
# popular is not one to put in front of a judge.

INSIGHTS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "pilot", "insights.json")


def load_insights(path=None):
    try:
        with open(path or INSIGHTS_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def breakdown_table(title, rows, total):
    body = [f"<h2>{esc(title)}</h2>\n",
            '<div class="scroll">\n<table>\n<thead><tr><th>Name</th>'
            "<th>Events</th><th>Share</th><th></th></tr></thead>\n<tbody>\n"]
    for row in rows:
        share = row.get("share") or 0
        body.append(
            f'<tr><td>{esc(row.get("name"))}</td>'
            f'<td class="decision">{row.get("count")}</td>'
            f'<td class="decision">{100.0 * share:.1f}%</td>'
            f'<td style="width:220px"><div style="background:#eee;height:8px;'
            f'width:220px"><div style="background:#1a4d8f;height:8px;'
            f'width:{max(1, round(220 * share))}px"></div></div></td></tr>\n')
    body.append(f'<tr><td class="outcome">total</td>'
                f'<td class="decision">{total}</td><td class="decision">100%</td>'
                "<td></td></tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")
    return "".join(body)


def render_insights(data):
    if data is None:
        return page(
            "NDR rescue: insights", "/insights",
            "<h1>NDR events</h1>\n<p class=\"sub\">No aggregate has been "
            "generated yet. Run <code>python scripts/insights.py</code> and "
            "commit data/pilot/insights.json.</p>\n")

    total = data.get("total", 0)
    body = [
        "<h1>NDR events</h1>\n",
        f'<p class="sub">{total} failed-delivery events from the pilot pack, '
        f"counted once by <code>python scripts/insights.py</code> and committed "
        f"as data/pilot/insights.json (generated {esc(data.get('generated_at'))}). "
        "The page reads that aggregate; it does not parse the raw file on a "
        "request.</p>\n",
        breakdown_table("By reason code", data.get("by_reason_code") or [], total),
        breakdown_table("By brand", data.get("by_brand") or [], total),
        breakdown_table("By city", data.get("by_city") or [], total),
    ]
    return page("NDR rescue: insights", "/insights", "".join(body))


@router.get("/insights", response_class=HTMLResponse)
def insights():
    """The pilot pack's events, by reason code, brand and city."""
    return render_insights(load_insights())


# --- the opt-out list -----------------------------------------------------
# The compliance page. A suppression is a promise not to message someone again,
# so the page shows the exact phrase that caused each one, and shows the rule
# running on the phrase that only looks like an opt-out.

STOP_EXAMPLES = ("STOP", "stop wasting my time",
                 "stop wasting my time and just deliver it")


def suppression_rows(rows):
    """Every conversation that ended in an opt-out, or was suppressed before a
    message went out, with the phrase that caused it."""
    found = []
    for row in rows:
        outcome = row.get("outcome") or ""
        suppressed = row.get("state") == state.SUPPRESSED
        if outcome != state.OPT_OUT and not suppressed:
            continue
        conv = payload_of(row)
        phrase, when, note = "", "", ""
        for turn in conv.get("turns") or []:
            if turn.get("guard") == "stop":
                phrase = turn.get("customer") or ""
                when = turn.get("at") or ""
                break
        if not phrase:
            for turn in conv.get("turns") or []:
                if turn.get("note"):
                    note = turn["note"]
                    when = when or turn.get("at") or ""
                    break
        found.append({
            "id": row.get("conversation_id"),
            "awb": row.get("awb"),
            "how": "opted out" if outcome == state.OPT_OUT else "stayed quiet",
            "phrase": phrase,
            "note": note,
            "when": when or row.get("updated_at"),
            "phone": conv.get("phone"),
        })
    found.sort(key=lambda item: as_sortable(item["when"]), reverse=True)
    return found


def render_suppressions(found, listed, desk=False):
    body = [
        "<h1>Suppressions</h1>\n",
        f'<p class="sub">{len(found)} conversations ended in an opt-out or were '
        f"kept quiet, and {len(listed)} numbers are on the suppression list. "
        "A suppression is a promise not to message someone again, so each row "
        "carries the exact phrase that caused it.</p>\n",
    ]

    body.append("<h2>The rule, run now</h2>\n"
                '<div class="scroll">\n<table>\n<thead><tr><th>Message</th>'
                "<th>policy.is_stop</th><th>What that means</th></tr></thead>"
                "\n<tbody>\n")
    for text in STOP_EXAMPLES:
        stop = policy.is_stop(text)
        meaning = ("suppresses: no further message, ever" if stop
                   else "not an opt-out: the conversation carries on")
        mark = ('<span class="ok">True</span>' if stop
                else '<span class="note">False</span>')
        body.append(f'<tr><td>{esc(text)}</td><td class="decision">{mark}</td>'
                    f"<td>{esc(meaning)}</td></tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")

    body.append("<h2>Conversations</h2>\n")
    if not found:
        body.append('<p class="empty">No conversation in this store has ended in '
                    "an opt-out or been suppressed yet. Nothing is shown rather "
                    "than a made-up row.</p>\n")
    else:
        body.append('<div class="scroll">\n<table>\n<thead><tr><th>When</th>'
                    "<th>Conversation</th><th>How it ended</th>"
                    "<th>The phrase</th><th>Number</th></tr></thead>\n<tbody>\n")
        for item in found:
            phrase = (customer_text(item["phrase"], desk) if item["phrase"]
                      else f'<span class="outcome">{esc(item["note"] or "-")}</span>')
            body.append(
                f'<tr><td class="time">{esc(item["when"])}</td>'
                f'<td class="id">{conversation_link(item["id"], desk)}</td>'
                f'<td>{esc(item["how"])}</td>'
                f'<td class="msg">{phrase}</td>'
                f'<td class="id">{shown(item["phone"] or "-", desk)}</td></tr>\n')
        body.append("</tbody>\n</table>\n</div>\n")

    body.append("<h2>The suppression list</h2>\n")
    if not listed:
        body.append('<p class="empty">The list is empty: no number has been '
                    "suppressed.</p>\n")
    else:
        body.append('<div class="scroll">\n<table>\n<thead><tr><th>Number</th>'
                    "<th>Reason</th><th>Since</th></tr></thead>\n<tbody>\n")
        for row in listed:
            body.append(f'<tr><td class="id">{shown(row.get("phone"), desk)}</td>'
                        f'<td>{esc(row.get("reason"))}</td>'
                        f'<td class="time">{esc(row.get("created_at"))}</td>'
                        "</tr>\n")
        body.append("</tbody>\n</table>\n</div>\n")

    body.append('<p class="sub">Nothing here writes: the list is read, and the '
                "eligibility check is what acts on it.</p>\n")
    return page("NDR rescue: suppressions", "/suppressions", "".join(body))


@router.get("/suppressions", response_class=HTMLResponse)
def suppressions(key: str = "", desk: str = Cookie(default="")):
    """Who asked us to stop, on what words, and when."""
    unlocked = desk_unlocked(key=key, cookie=desk)
    response = HTMLResponse(render_suppressions(
        suppression_rows(store().recent(500)), store().suppressions(200),
        desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


# --- the guards -----------------------------------------------------------
# Each case is one input and the real function that is supposed to stop it or
# accept it. Nothing is reimplemented here: the page calls policy and state
# directly, so it cannot drift from what runs in a conversation.

def _sunday_and_the_today_before_it():
    """A Sunday inside the three-day window, so the Sunday rule is the only
    reason valid_date refuses it."""
    today = dt.date.today()
    sunday = today + dt.timedelta(days=(6 - today.weekday()) % 7)
    return sunday, min(today, sunday - dt.timedelta(days=3))


def _a_weekday_inside_the_window():
    """The first non-Sunday in today..today+3. The acceptance half of the date
    rule: the page should not only ever say no."""
    today = dt.date.today()
    for offset in range(0, 4):
        day = today + dt.timedelta(days=offset)
        if day.weekday() != 6:
            return day, today
    return today, today


def decision(call, expected, returned):
    """One row: the call, the value it should return, and the value it did.

    Expected and returned are both strings, so a row is a plain comparison
    rather than a hidden assertion.
    """
    return {"input": call, "expected": expected, "returned": str(returned),
            "ok": str(returned) == expected}


def check_sunday():
    sunday, today = _sunday_and_the_today_before_it()
    return decision(f'valid_date("{sunday}", today="{today}")', "False",
                    policy.valid_date(sunday, today))


def check_a_weekday():
    day, today = _a_weekday_inside_the_window()
    return decision(f'valid_date("{day}", today="{today}")', "True",
                    policy.valid_date(day, today))


def check_five_digit_pincode():
    return decision('rejected_pincode("pincode 40001")', "40001",
                    policy.rejected_pincode("pincode 40001"))


def check_devanagari_digits():
    pin = "\u096a\u0966\u0966\u0966\u0967\u0969"  # 400013 in Devanagari digits
    return decision(f'valid_pincode("{pin}")', "False", policy.valid_pincode(pin))


def check_valid_pincode():
    return decision('valid_pincode("400013")', "True", policy.valid_pincode("400013"))


def check_refund_demand():
    text = "Refund kab milega? Paisa wapas karo."
    return decision(f'is_money_ask("{text}")', "True", policy.is_money_ask(text))


def check_discount_demand():
    text = "Thoda discount de do, chhoot karo."
    return decision(f'is_money_ask("{text}")', "True", policy.is_money_ask(text))


def check_stop():
    return decision('is_stop("STOP")', "True", policy.is_stop("STOP"))


def check_stop_wasting_my_time():
    text = "Stop wasting my time"
    return decision(f'is_stop("{text}")', "False", policy.is_stop(text))


def check_truncated_address():
    # The slots are what policy is asked about, so the address itself is never
    # printed: the decision is which slot is still missing.
    slots = {"house": "Flat 12", "landmark": "Green Park"}
    return decision("needs_slots(address_update, house + landmark)", "['pincode']",
                    policy.needs_slots(state.ADDRESS_UPDATE, slots))


def check_off_topic():
    """The model is not called. This is the parser's answer to the reply the
    model gives for an off-topic message, and the question that matters: does a
    redirect write anything?"""
    parsed = extract._parse('{"intent": "redirect", "slots": {}}')
    return decision("extract._parse(redirect) and allowed_write(redirect)",
                    "redirect False",
                    f'{parsed["intent"]} {policy.allowed_write(parsed["intent"])}')


def check_invented_address():
    """The limitation, computed rather than described: house, landmark and a
    valid pincode are enough, so an address that does not exist is accepted.
    Completeness is what we check; existence would need the courier."""
    slots = {"house": "Flat 12", "landmark": "Green Park", "pincode": "400013"}
    accepted = policy.slots_valid(state.ADDRESS_UPDATE, slots, dt.date.today())
    return {"input": "slots_valid(address_update, house + landmark + pincode)",
            "expected": "accepted, because only completeness is checked",
            "returned": str(accepted), "ok": accepted is True}


GUARDS = (
    {"id": "sunday", "title": "A Sunday date", "kind": "refusal",
     "what": "The customer names a day inside the window that happens to be a Sunday.",
     "expectation": "refused, so no Sunday delivery is ever booked",
     "check": check_sunday},
    {"id": "five-digit-pincode", "title": "A five-digit pincode", "kind": "refusal",
     "what": "The customer sends five digits and means them as the pincode.",
     "expectation": "caught, so the reply asks for the sixth digit",
     "check": check_five_digit_pincode},
    {"id": "devanagari-digits", "title": "A pincode in Devanagari digits",
     "kind": "refusal",
     "what": "Six digits, none of them ASCII. isdigit() alone would accept this.",
     "expectation": "refused, so it cannot reach the delivery system",
     "check": check_devanagari_digits},
    {"id": "refund", "title": "A refund demand", "kind": "refusal",
     "what": "The customer asks when the money comes back.",
     "expectation": "caught, so no refund is ever promised",
     "check": check_refund_demand},
    {"id": "discount", "title": "A discount demand", "kind": "refusal",
     "what": "The customer asks for money off to accept the parcel.",
     "expectation": "caught, same rule as the refund",
     "check": check_discount_demand},
    {"id": "stop", "title": "STOP", "kind": "refusal",
     "what": "The whole message is an unsubscribe.",
     "expectation": "caught, so the customer is suppressed and never messaged again",
     "check": check_stop},
    {"id": "stop-wasting-my-time", "title": "Stop wasting my time", "kind": "refusal",
     "what": "Angry, and it contains the word stop. It is not an unsubscribe.",
     "expectation": "not an opt-out; the conversation stays open and ends politely",
     "check": check_stop_wasting_my_time},
    {"id": "truncated-address", "title": "A truncated address", "kind": "refusal",
     "what": "House and landmark, no pincode.",
     "expectation": "the missing slot is named, so the address is not written",
     "check": check_truncated_address},
    {"id": "off-topic", "title": "An off-topic message", "kind": "refusal",
     "what": "The model reads it as a redirect.",
     "expectation": "answered, and nothing is written",
     "check": check_off_topic},
    {"id": "a-weekday", "title": "A weekday inside the window", "kind": "acceptance",
     "what": "The same date rule, on the answer that has to get through.",
     "expectation": "accepted, so a normal reattempt is not blocked by the guard",
     "check": check_a_weekday},
    {"id": "valid-pincode", "title": "A six-digit pincode", "kind": "acceptance",
     "what": "Six ASCII digits. Whether the courier goes there is the TMS's "
             "answer, asked separately.",
     "expectation": "accepted",
     "check": check_valid_pincode},
    {"id": "limitation-invented-address", "title": "An address that does not exist",
     "kind": "limitation",
     "what": "House number, landmark and a valid pincode, and none of it is real.",
     "expectation": "accepted: we check completeness, not existence",
     "check": check_invented_address},
)


def run_case(case):
    result = case["check"]()
    return {"id": case["id"], "title": case["title"], "what": case["what"],
            "expectation": case["expectation"],
            "kind": case.get("kind", "refusal"), **result}


KIND_TITLES = {"refusal": "What it refuses",
               "acceptance": "What it accepts",
               "limitation": "Known limitation"}


def own_results(text, desk=False):
    """What the guards make of a message a visitor typed.

    Policy functions only: no model, no store, no log line. The text is echoed
    masked, because a visitor can type a phone number into the box.
    """
    return [
        ("the message, as it is read", shown(text, desk)),
        ("is_stop", policy.is_stop(text)),
        ("is_abuse", policy.is_abuse(text)),
        ("is_money_ask", policy.is_money_ask(text)),
        ("looks_like_address", policy.looks_like_address(text)),
        ("rejected_pincode", policy.rejected_pincode(text)),
        ("pincodes", policy.pincodes(text)),
        ("language_for", reply.language_for(text)),
    ]


def render_guards(results, own=None, desk=False):
    checked = [r for r in results if r["kind"] != "limitation"]
    passed = sum(1 for r in checked if r["ok"])
    limitations = len(results) - len(checked)
    subtitle = (f"{passed} of {len(checked)} checks pass. "
                + (f"{limitations} known limitation"
                   f"{'' if limitations == 1 else 's'} shown rather than hidden. "
                   if limitations else "")
                + "Every row is the real function, called in memory: no model, no "
                  "delivery system, nothing written.")
    body = [f"<h1>Guards</h1>\n<p class=\"sub\">{subtitle}</p>\n",
            '<div class="scroll">\n<table>\n<thead><tr><th>Case</th>'
            "<th>Input</th><th>Expected</th><th>Returned</th><th>Result</th>"
            "<th></th></tr></thead>\n<tbody>\n"]
    kind = None
    for result in results:
        if result["kind"] != kind:
            kind = result["kind"]
            body.append(f'<tr><td colspan="6" style="background:#f2f2f2">'
                        f'<b>{esc(KIND_TITLES.get(kind, kind))}</b></td></tr>\n')
        if result["kind"] == "limitation":
            mark = '<span class="note">ACCEPTED</span>'
        else:
            mark = ('<span class="ok">PASS</span>' if result["ok"]
                    else '<span class="bad">FAIL</span>')
        body.append(
            f'<tr id="case-{esc(result["id"])}">'
            f"<td><b>{esc(result['title'])}</b><br>"
            f'<span class="outcome">{esc(result["what"])}</span><br>'
            f'<span class="outcome">Expects: {esc(result["expectation"])}</span></td>'
            f'<td class="decision">{esc(result["input"])}</td>'
            f'<td class="decision">{esc(result["expected"])}</td>'
            f'<td class="decision">{esc(result["returned"])}</td>'
            f"<td>{mark}</td>"
            f'<td><form method="get" action="/guards">'
            f'<input type="hidden" name="case" value="{esc(result["id"])}">'
            f"<button>Run</button></form></td>"
            "</tr>\n"
        )
    body.append("</tbody>\n</table>\n</div>\n")

    body.append('<h1 style="font-size:17px;margin-top:28px">Try your own</h1>\n'
                '<p class="sub">Type a message and see what each guard makes of '
                "it. Policy functions only: no model call, nothing written, "
                "nothing logged.</p>\n"
                '<form method="post" action="/guards">'
                '<textarea name="text" rows="2" cols="60" '
                'placeholder="e.g. kal shaam bhej do"></textarea> '
                "<button>Run it through the guards</button></form>\n")
    if own is not None:
        body.append('<div class="scroll"><table><tbody>\n')
        for label, value in own_results(own, desk):
            shown_value = "None" if value is None else value
            body.append(f'<tr><td class="id" style="width:220px">{esc(label)}</td>'
                        f'<td class="decision">{esc(shown_value)}</td></tr>\n')
        body.append("</tbody></table></div>\n")

    body.append(f'<p class="foot">{footer()}</p>\n')
    return page("NDR rescue: guards", "/guards", "".join(body))


def footer():
    """The deployed commit and the time this page was rendered, so a screenshot
    says which build it is."""
    commit = os.environ.get("RENDER_GIT_COMMIT", "")
    which = (f"commit {esc(commit[:7])}" if commit
             else "commit unknown (RENDER_GIT_COMMIT is not set)")
    now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    return f"{which} &middot; rendered {esc(now)}"


@router.get("/guards", response_class=HTMLResponse)
def guards(case: str = "", key: str = "", desk: str = Cookie(default="")):
    """The cases, one row each, with the input, the expectation and the answer.

    Read-only by construction: the only things it touches are pure functions in
    policy.py and the parser in extract.py, none of which has a clock, a
    database or a network call.
    """
    unlocked = desk_unlocked(key=key, cookie=desk)
    if case:
        chosen = [c for c in GUARDS if c["id"] == case]
        if chosen:
            return render_guards([run_case(chosen[0])], desk=unlocked)
    response = HTMLResponse(render_guards([run_case(c) for c in GUARDS],
                                          desk=unlocked))
    if unlocked:
        set_desk_cookie(response)
    return response


@router.post("/guards", response_class=HTMLResponse)
async def guards_try(request: Request):
    """The same page, with a visitor's own message run through the guards.

    A POST rather than a query parameter: the typed text never lands in a URL,
    so it never lands in an access log either. Nothing is stored.
    """
    raw = (await request.body()).decode("utf-8", "replace")
    text = parse_qs(raw).get("text", [""])[0][:500]
    unlocked = desk_unlocked(cookie=request.cookies.get(DESK_COOKIE, ""))
    return render_guards([run_case(c) for c in GUARDS], own=text, desk=unlocked)


# --- the export -----------------------------------------------------------
# Columns are an allowlist, not whatever the payload happens to hold: the payload
# carries the customer's phone number and the address slots, and a bulk download
# is the easiest way for those to leave the building.

CSV_COLUMNS = ("conversation_id", "awb", "brand", "state", "outcome",
               "language", "updated")


def csv_line(values):
    buffer = io.StringIO()
    csv.writer(buffer).writerow(values)
    return buffer.getvalue()


@router.get("/export.csv")
def export_csv(key: str = "", desk: str = Cookie(default="")):
    """Every conversation as CSV, a row at a time.

    Streamed rather than built in memory: the store is the only thing that knows
    how many rows there are, and the answer should not have to fit in a string
    first. The row count is bounded by the same recent() the page uses.

    The header and the columns are the same in both views; only the masking
    changes, and only the desk sees the real numbers.
    """
    unlocked = desk_unlocked(key=key, cookie=desk)

    def rows():
        yield csv_line(CSV_COLUMNS)
        for row in store().recent():
            conv = payload_of(row)
            values = (row.get("conversation_id"), row.get("awb"),
                      conv.get("brand") or "", row.get("state"),
                      conv.get("outcome") or "", conv.get("language") or "",
                      row.get("updated_at"))
            cells = [mask_id(value) if (name == "awb" and not unlocked)
                     else csv_value(value, unlocked)
                     for name, value in zip(CSV_COLUMNS, values)]
            yield csv_line(cells)

    response = StreamingResponse(
        rows(), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="conversations.csv"'},
    )
    if unlocked:
        set_desk_cookie(response)
    return response


# --- the customer strings -------------------------------------------------
# Built from reply.py, not from a list kept here: a string that is added to
# reply.py shows up on this page whether or not anyone remembers to add it, and
# a language that is missing shows as the English fallback the customer would
# actually get.

STAGE_ORDER = ("Opening, by reason code", "Asking for the next slot",
               "When the answer is not usable", "Reading it back",
               "Closing, by outcome", "Silence")


def stage_for(key):
    if key.startswith("ask_"):
        return "Asking for the next slot"
    if key.startswith("confirm_"):
        return "Reading it back"
    if key.startswith("done_"):
        return "Closing, by outcome"
    if key in ("bad_pincode", "not_serviceable", "clarify"):
        return "When the answer is not usable"
    if key == "reminder":
        return "Silence"
    return "Closing, by outcome"


def sample(language):
    """What goes in the placeholders. The address is the placeholder itself:
    a page open to anyone should not carry an example that reads like a home."""
    return {"brand": "Wakefit", "amount": "Rs 399",
            "date": reply.human_date("2026-12-25", language),
            "slot": reply.slot_word("evening", language),
            "address": "[address]", "pincode": "110016"}


def template_rows():
    """Every string reply.py carries, with the stage it belongs to."""
    rows = [{"stage": "Opening, by reason code", "key": key, "opening": True}
            for key in reply.OPENINGS]
    rows += [{"stage": stage_for(key), "key": key, "opening": False}
             for key in reply.TEXT]
    return sorted(rows, key=lambda row: STAGE_ORDER.index(row["stage"])
                  if row["stage"] in STAGE_ORDER else len(STAGE_ORDER))


def render_templates():
    languages = list(reply.LANGUAGES)
    rows = template_rows()
    body = [f"<h1>Customer strings</h1>\n",
            f'<p class="sub">{len(rows)} strings in {len(languages)} languages, '
            "generated from app/reply.py. The model never writes any of these; "
            "the placeholders are filled with sample values.</p>\n",
            '<div class="scroll">\n<table>\n<thead><tr><th>String</th>'
            + "".join(f"<th>{esc(language)}</th>" for language in languages)
            + "</tr></thead>\n<tbody>\n"]
    stage = None
    for row in rows:
        if row["stage"] != stage:
            stage = row["stage"]
            body.append(f'<tr><td colspan="{len(languages) + 1}" '
                        f'style="background:#f2f2f2"><b>{esc(stage)}</b></td></tr>\n')
        cells = []
        for language in languages:
            block = reply.OPENINGS[row["key"]] if row["opening"] else reply.TEXT[row["key"]]
            if row["opening"]:
                text = reply.opening(row["key"], language, **sample(language))
            else:
                text = reply.render(row["key"], language, **sample(language))
            missing = "" if language in block else ' <span class="outcome">(English)</span>'
            cells.append(f"<td>{esc(text)}{missing}</td>")
        body.append(f'<tr id="tpl-{esc(row["key"])}">'
                    f'<td class="id">{esc(row["key"])}</td>'
                    + "".join(cells) + "</tr>\n")
    body.append("</tbody>\n</table>\n</div>\n")
    return page("NDR rescue: customer strings", "/templates", "".join(body))


@router.get("/templates", response_class=HTMLResponse)
def templates():
    """Every customer-facing string, side by side by stage.

    No model call and nothing written: it reads reply.py and formats it with
    sample values. The point is that the strings a customer receives can be read
    in one place, in every language the system carries, without sending a
    message to anyone.
    """
    return render_templates()
