"""HTTP routes.

Two endpoints matter: the ones the evaluator calls. Everything else here is
health and the optional webhook.

Three rules from the brief are enforced in this file and nowhere else:
the TMS key comes from the request, it is never written to disk or to a log,
and a second call for the same AWB is answered rather than refused, because the
tests re-run.
"""

import datetime as dt
import os
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import flow, state, store as store_module, tms as tms_module

app = FastAPI(title="NDR rescue")

DB_PATH = os.environ.get("DB_PATH", "rescue.db")
DATABASE_URL = os.environ.get("DATABASE_URL")


def make_store():
    """Postgres when the host gives us a URL, SQLite otherwise.

    The two files have the same methods, so nothing above this line knows which
    one it got. Tests never set DATABASE_URL and stay offline.
    """
    if DATABASE_URL:
        from .pg import PgStore
        return PgStore(DATABASE_URL)
    return store_module.Store(DB_PATH)


store = make_store()

# Per-key clients, so each key keeps its own rate-limit window. Held in memory
# on purpose: an API key must not end up in the database or a log line.
_clients = {}
_keys_by_conversation = {}
_locks = {}
_guard = threading.Lock()


def today():
    return dt.date.today()


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def client_for(api_key):
    if not api_key:
        raise HTTPException(400, "tms_api_key is required")
    with _guard:
        if api_key not in _clients:
            _clients[api_key] = tms_module.Tms(api_key=api_key)
        return _clients[api_key]


def lock_for(conversation_id):
    with _guard:
        return _locks.setdefault(conversation_id, threading.Lock())


def find_ndr(awb, client):
    """The NDR row for one AWB. The reason code lives here, not on the shipment."""
    result = client.request("GET", f"/v1/ndr?awb={awb}")
    if not result.ok or not isinstance(result.body, dict):
        return None
    rows = result.body.get("data") or []
    return rows[0] if rows else None


# --- the eval hook --------------------------------------------------------

class OpenIn(BaseModel):
    awb: str
    tms_api_key: str


class MessageIn(BaseModel):
    text: str


def as_messages(texts):
    return [{"text": t} for t in texts if t]


@app.post("/api/eval/conversations")
def open_conversation(body: OpenIn):
    client = client_for(body.tms_api_key)

    ndr = find_ndr(body.awb, client)
    if ndr is None:
        raise HTTPException(404, f"no NDR found for {body.awb}")

    conversation_id = ndr.get("ndr_id") or body.awb
    with lock_for(conversation_id):
        # A repeat call for the same AWB is answered from where it got to,
        # not restarted: the tests re-run conversations.
        existing = store.load(conversation_id)
        if existing is not None:
            _keys_by_conversation[conversation_id] = body.tms_api_key
            return {"conversation_id": conversation_id,
                    "messages": as_messages(existing.get("last_messages", []))}

        conv, messages = flow.start(ndr, now(), store, client, today())
        conv["last_messages"] = messages
        store.save(conv, now())
        _keys_by_conversation[conversation_id] = body.tms_api_key

    return {"conversation_id": conversation_id, "messages": as_messages(messages)}


@app.post("/api/eval/conversations/{conversation_id}/messages")
def send_message(conversation_id: str, body: MessageIn):
    conv = store.load(conversation_id)
    if conv is None:
        raise HTTPException(404, f"unknown conversation {conversation_id}")

    api_key = _keys_by_conversation.get(conversation_id)
    client = client_for(api_key)

    with lock_for(conversation_id):
        conv, messages = flow.handle(conv, body.text, now(), store, client, today())
        conv["last_messages"] = messages
        store.save(conv, now())

    return {"conversation_id": conversation_id,
            "state": conv["state"],
            "messages": as_messages(messages)}


@app.get("/health")
def health():
    """Touches the database on purpose: a free Postgres project pauses after a
    week of no activity, and a health check is the cheapest way to keep it awake.

    It also names the backend, because a 200 is not enough. With DATABASE_URL
    unset the app silently falls back to SQLite in /tmp, which on the host means
    a service that looks healthy and loses every conversation on the next
    restart. Seeing "sqlite" in production is the bug, not the reassurance.
    """
    try:
        store.ping()
    except Exception:
        return {"ok": False, "db": "unreachable", "store": store.backend}
    return {"ok": True, "db": "ok", "store": store.backend}


# --- optional: the webhook the TMS can push to ----------------------------

@app.post("/webhook")
def webhook(event: dict):
    """ndr.created from the TMS. Unauthenticated on purpose in the sandbox; the
    poller below is the path that runs in production here."""
    return {"received": True}


def poll_once(api_key):
    """Every open NDR row, one conversation each. The cron path."""
    client = client_for(api_key)
    started = 0
    for ndr in client.all_ndr(status="open"):
        if store.load(ndr.get("ndr_id") or ndr["awb"]) is not None:
            continue
        flow.start(ndr, now(), store, client, today())
        started += 1
    return started
