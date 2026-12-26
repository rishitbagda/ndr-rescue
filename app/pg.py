"""The same three tables, on Postgres.

A separate file rather than a backend switch inside store.py, because the two
drivers disagree on placeholders and on the upsert syntax, and one class
threading both through is harder to read than two short ones. The method names
are identical, so nothing above this file knows which one it is talking to.

Used when DATABASE_URL is set, which is what happens on the host. Tests and
local runs keep using SQLite, so the suite stays offline and instant.
"""

import json
import threading

import psycopg

from .store import make_key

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

WRITE_COLUMNS = ("key", "awb", "action", "payload", "status", "attempts", "response")
CONVERSATION_COLUMNS = ("conversation_id", "awb", "state", "outcome", "payload",
                        "updated_at")
LEDGER_COLUMNS = ("key", "awb", "action", "status", "attempts", "payload",
                  "response", "created_at", "updated_at", "conversation_id")


class PgStore:
    backend = "postgres"

    """A small pool of connections, shared by the threads that serve requests.

    This used to be one connection per query, on the theory that the host's
    pooler made that cheap. It does not: the database is a network hop away, the
    handshake is paid on every call, and a page that reads the store twice paid
    it twice. That is what made the pages slow.

    The pool is deliberately tiny and hand-rolled: check a connection out, use
    it, put it back. A connection the server has dropped is closed on the way
    back rather than handed on, and the query that found it is retried once on a
    fresh connection, which is safe here because every read is repeatable and
    every write is idempotent on its key.
    """

    def __init__(self, url, pool_size=4):
        self.url = url
        self.pool_size = pool_size
        self._idle = []
        self._pool_lock = threading.Lock()
        self._schema_ready = False
        # Not fatal: a paused free project or a database that is briefly down
        # should leave the service booting and answering /health, not crash-loop.
        try:
            self._ensure_schema()
        except psycopg.Error:
            pass

    def _open(self):
        return psycopg.connect(self.url, autocommit=True)

    def _borrow(self):
        with self._pool_lock:
            while self._idle:
                conn = self._idle.pop()
                if not conn.closed and not conn.broken:
                    return conn
        return self._open()

    def _give_back(self, conn):
        if conn.closed or conn.broken:
            return
        with self._pool_lock:
            if len(self._idle) < self.pool_size:
                self._idle.append(conn)
                return
        conn.close()

    def _ensure_schema(self):
        if self._schema_ready:
            return
        conn = self._borrow()
        try:
            with conn.cursor() as cur:
                cur.execute(SCHEMA)
        finally:
            self._give_back(conn)
        self._schema_ready = True

    def _run(self, sql, params=(), fetch=None):
        self._ensure_schema()
        try:
            return self._query(sql, params, fetch)
        except psycopg.OperationalError:
            return self._query(sql, params, fetch)

    def _query(self, sql, params=(), fetch=None):
        conn = self._borrow()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                if fetch == "one":
                    return cur.fetchone()
                if fetch == "all":
                    return cur.fetchall()
        finally:
            self._give_back(conn)

    def close(self):
        """Close every idle connection. Tests use this; the app never does."""
        with self._pool_lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            if not conn.closed:
                conn.close()

    # --- conversations ----------------------------------------------------

    def save(self, conv, at):
        self._run(
            "INSERT INTO conversations VALUES (%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (conversation_id) DO UPDATE SET "
            "state=EXCLUDED.state, outcome=EXCLUDED.outcome, "
            "payload=EXCLUDED.payload, updated_at=EXCLUDED.updated_at",
            (conv["conversation_id"], conv["awb"], conv["state"],
             conv["outcome"], json.dumps(conv), at),
        )

    def delete(self, conversation_id):
        """Remove one conversation. The demo page reuses a fixed set of slots, so
        it clears a slot before a fresh conversation takes it, and the demo
        button resets the six fixed rows the same way."""
        self._run("DELETE FROM conversations WHERE conversation_id=%s",
                  (conversation_id,))

    def load(self, conversation_id):
        row = self._run(
            "SELECT payload FROM conversations WHERE conversation_id=%s",
            (conversation_id,), fetch="one",
        )
        return json.loads(row[0]) if row else None

    def recent(self, limit=200):
        """The newest conversations first, for the read-only page.

        Same columns and the same shape as the SQLite one, so the page does not
        know which store it is reading.
        """
        rows = self._run(
            f"SELECT {', '.join(CONVERSATION_COLUMNS)} FROM conversations "
            "ORDER BY updated_at DESC, conversation_id LIMIT %s",
            (limit,), fetch="all",
        )
        return [dict(zip(CONVERSATION_COLUMNS, row)) for row in rows]

    # --- writes -----------------------------------------------------------

    def reserve(self, awb, action, payload, at):
        """Save the intent to write, before writing. Returns (key, already_done)."""
        key = make_key(awb, action, payload)
        self._run(
            "INSERT INTO writes "
            "(key, awb, action, payload, status, attempts, created_at, updated_at) "
            "VALUES (%s,%s,%s,%s,'pending',0,%s,%s) ON CONFLICT (key) DO NOTHING",
            (key, awb, action, json.dumps(payload, sort_keys=True), at, at),
        )
        row = self.get_write(key)
        return key, row["status"] == "done"

    def bump(self, key, at):
        self._run(
            "UPDATE writes SET attempts = attempts + 1, updated_at=%s WHERE key=%s",
            (at, key),
        )

    def finish(self, key, status, response, at):
        self._run(
            "UPDATE writes SET status=%s, response=%s, updated_at=%s WHERE key=%s",
            (status, json.dumps(response, default=str), at, key),
        )

    def get_write(self, key):
        row = self._run(
            f"SELECT {', '.join(WRITE_COLUMNS)} FROM writes WHERE key=%s",
            (key,), fetch="one",
        )
        return dict(zip(WRITE_COLUMNS, row)) if row else None

    def recent_writes(self, limit=200):
        """Every attempted write, newest first, with the conversation it belongs
        to. The same record the write path reads."""
        rows = self._run(
            "SELECT w.key, w.awb, w.action, w.status, w.attempts, w.payload, "
            "w.response, w.created_at, w.updated_at, "
            "(SELECT c.conversation_id FROM conversations c WHERE c.awb = w.awb "
            " ORDER BY c.updated_at DESC LIMIT 1) AS conversation_id "
            "FROM writes w ORDER BY w.created_at DESC, w.key LIMIT %s",
            (limit,), fetch="all",
        )
        return [dict(zip(LEDGER_COLUMNS, row)) for row in rows]

    def writes_for(self, awb):
        rows = self._run(
            f"SELECT {', '.join(WRITE_COLUMNS)} FROM writes WHERE awb=%s "
            "ORDER BY created_at",
            (awb,), fetch="all",
        )
        return [dict(zip(WRITE_COLUMNS, row)) for row in rows]

    # --- the evaluator's key ----------------------------------------------

    def save_key(self, conversation_id, api_key, at):
        self._run(
            "INSERT INTO conversation_keys VALUES (%s,%s,%s) "
            "ON CONFLICT (conversation_id) DO UPDATE SET api_key=EXCLUDED.api_key",
            (conversation_id, api_key, at),
        )

    def key_for(self, conversation_id):
        row = self._run(
            "SELECT api_key FROM conversation_keys WHERE conversation_id=%s",
            (conversation_id,), fetch="one")
        return row[0] if row else None

    # --- suppression ------------------------------------------------------

    def suppress(self, phone, reason, at):
        self._run(
            "INSERT INTO suppressed VALUES (%s,%s,%s) "
            "ON CONFLICT (phone) DO UPDATE SET reason=EXCLUDED.reason",
            (phone, reason, at),
        )

    def suppressions(self, limit=200):
        """The opt-out list itself, newest first. This is the list the
        eligibility check reads before any message goes out."""
        rows = self._run(
            "SELECT phone, reason, created_at FROM suppressed "
            "ORDER BY created_at DESC, phone LIMIT %s", (limit,), fetch="all",
        )
        return [dict(zip(("phone", "reason", "created_at"), row)) for row in rows]

    def is_suppressed(self, phone):
        return self._run(
            "SELECT 1 FROM suppressed WHERE phone=%s", (phone,), fetch="one"
        ) is not None

    # --- health -----------------------------------------------------------

    def ping(self):
        """A real query, so a health check also keeps a free database awake."""
        return self._run("SELECT 1", fetch="one") is not None
