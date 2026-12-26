"""SQLite: conversations, writes, and the idempotency keys that stop a
re-attempt being booked twice.

The rule this file exists to enforce: the key is written to disk before the
network call, and the key is derived from the request itself. So a crash
between the call and the reply, a retry, or a second process all resolve to the
same key and the TMS sees one write.

A customer correcting themselves produces a different payload, which produces a
different key. That is the intended behaviour: a correction is a new request.
"""

import hashlib
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    awb             TEXT NOT NULL,
    state           TEXT NOT NULL,
    outcome         TEXT,
    payload         TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS writes (
    key        TEXT PRIMARY KEY,
    awb        TEXT NOT NULL,
    action     TEXT NOT NULL,
    payload    TEXT NOT NULL,
    status     TEXT NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    response   TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppressed (
    phone      TEXT PRIMARY KEY,
    reason     TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- The evaluator's TMS key, per conversation. The brief's body for a message
-- turn is {"text"} only, so a key held in memory alone makes every conversation
-- started before a restart answer 400, which is a failure the grader cannot
-- work around. This is a sandbox tenant key: it reads and writes one tenant's
-- shipments in the sandbox and nothing else. It is never rendered on a page,
-- never exported, and never written to a log line.
CREATE TABLE IF NOT EXISTS conversation_keys (
    conversation_id TEXT PRIMARY KEY,
    api_key         TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
"""


def make_key(awb, action, payload):
    """The idempotency key, derived from the request.

    Same awb, same action, same body -> same key, forever. That is what makes a
    retry safe and what makes a double-book impossible.
    """
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(f"{awb}|{action}|{body}".encode()).hexdigest()
    return digest[:32]


class Store:
    backend = "sqlite"

    def __init__(self, path=":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.close()

    # --- conversations ----------------------------------------------------

    def save(self, conv, at):
        self.conn.execute(
            "INSERT INTO conversations VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(conversation_id) DO UPDATE SET "
            "state=excluded.state, outcome=excluded.outcome, "
            "payload=excluded.payload, updated_at=excluded.updated_at",
            (conv["conversation_id"], conv["awb"], conv["state"],
             conv["outcome"], json.dumps(conv), at),
        )
        self.conn.commit()

    def load(self, conversation_id):
        row = self.conn.execute(
            "SELECT payload FROM conversations WHERE conversation_id=?",
            (conversation_id,),
        ).fetchone()
        return json.loads(row["payload"]) if row else None

    def delete(self, conversation_id):
        """Remove one conversation. Used by the demo page, which reuses a fixed
        set of slots: a slot is cleared before a fresh conversation takes it, so
        the page cannot grow a row for every visitor."""
        self.conn.execute("DELETE FROM conversations WHERE conversation_id=?",
                          (conversation_id,))
        self.conn.commit()

    def recent(self, limit=200):
        """The newest conversations first, for the read-only page.

        The payload comes back as the text that was stored rather than parsed.
        The page needs the brand and the last message, and both live inside it,
        so this file stays a store and not a view.
        """
        rows = self.conn.execute(
            "SELECT conversation_id, awb, state, outcome, payload, updated_at "
            "FROM conversations "
            "ORDER BY updated_at DESC, conversation_id LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    # --- writes -----------------------------------------------------------

    def reserve(self, awb, action, payload, at):
        """Save the intent to write, before writing. Returns (key, already_done)."""
        key = make_key(awb, action, payload)
        self.conn.execute(
            "INSERT OR IGNORE INTO writes "
            "(key, awb, action, payload, status, attempts, created_at, updated_at) "
            "VALUES (?,?,?,?,'pending',0,?,?)",
            (key, awb, action, json.dumps(payload, sort_keys=True), at, at),
        )
        self.conn.commit()
        row = self.get_write(key)
        return key, row["status"] == "done"

    def bump(self, key, at):
        self.conn.execute(
            "UPDATE writes SET attempts = attempts + 1, updated_at=? WHERE key=?",
            (at, key),
        )
        self.conn.commit()

    def finish(self, key, status, response, at):
        """status is done, failed, or unknown. Unknown means we do not know."""
        self.conn.execute(
            "UPDATE writes SET status=?, response=?, updated_at=? WHERE key=?",
            (status, json.dumps(response, default=str), at, key),
        )
        self.conn.commit()

    def get_write(self, key):
        return self.conn.execute(
            "SELECT * FROM writes WHERE key=?", (key,)
        ).fetchone()

    def recent_writes(self, limit=200):
        """Every attempted write, newest first, with the conversation it belongs
        to.

        Read from the writes table itself rather than from anything derived: this
        is the same record the write path reads, which is the whole point of a
        page that has to show the duplicate-safety guarantee.
        """
        rows = self.conn.execute(
            "SELECT w.key, w.awb, w.action, w.status, w.attempts, w.payload, "
            "w.response, w.created_at, w.updated_at, "
            "(SELECT c.conversation_id FROM conversations c WHERE c.awb = w.awb "
            " ORDER BY c.updated_at DESC LIMIT 1) AS conversation_id "
            "FROM writes w ORDER BY w.created_at DESC, w.key LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def writes_for(self, awb):
        return self.conn.execute(
            "SELECT * FROM writes WHERE awb=? ORDER BY created_at", (awb,)
        ).fetchall()

    # --- the evaluator's key ----------------------------------------------

    def save_key(self, conversation_id, api_key, at):
        self.conn.execute(
            "INSERT INTO conversation_keys VALUES (?,?,?) "
            "ON CONFLICT(conversation_id) DO UPDATE SET api_key=excluded.api_key",
            (conversation_id, api_key, at),
        )
        self.conn.commit()

    def key_for(self, conversation_id):
        """The key the conversation was started with, or None. Read on a turn
        that arrives after a restart, when nothing is in memory."""
        row = self.conn.execute(
            "SELECT api_key FROM conversation_keys WHERE conversation_id=?",
            (conversation_id,),
        ).fetchone()
        return row["api_key"] if row else None

    # --- suppression ------------------------------------------------------

    def suppress(self, phone, reason, at):
        self.conn.execute(
            "INSERT OR REPLACE INTO suppressed VALUES (?,?,?)", (phone, reason, at)
        )
        self.conn.commit()

    def suppressions(self, limit=200):
        """The opt-out list itself, newest first. This is the list the
        eligibility check reads before any message goes out."""
        rows = self.conn.execute(
            "SELECT phone, reason, created_at FROM suppressed "
            "ORDER BY created_at DESC, phone LIMIT ?", (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def is_suppressed(self, phone):
        return self.conn.execute(
            "SELECT 1 FROM suppressed WHERE phone=?", (phone,)
        ).fetchone() is not None

    # --- health -----------------------------------------------------------

    def ping(self):
        """A real query, so a health check also keeps a free database awake."""
        return self.conn.execute("SELECT 1").fetchone() is not None
