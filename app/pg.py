"""The same three tables, on Postgres.

A separate file rather than a backend switch inside store.py, because the two
drivers disagree on placeholders and on the upsert syntax, and one class
threading both through is harder to read than two short ones. The method names
are identical, so nothing above this file knows which one it is talking to.

Used when DATABASE_URL is set, which is what happens on the host. Tests and
local runs keep using SQLite, so the suite stays offline and instant.
"""

import json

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
"""

WRITE_COLUMNS = ("key", "awb", "action", "payload", "status", "attempts", "response")
CONVERSATION_COLUMNS = ("conversation_id", "awb", "state", "outcome", "payload",
                        "updated_at")
LEDGER_COLUMNS = ("key", "awb", "action", "status", "attempts", "payload",
                  "response", "created_at", "updated_at", "conversation_id")


class PgStore:
    backend = "postgres"

    """One connection per operation. The host's pooler makes that cheap, and it
    means a dropped connection is never a stale handle in a long-lived object."""

    def __init__(self, url):
        self.url = url
        self._schema_ready = False
        # Not fatal: a paused free project or a database that is briefly down
        # should leave the service booting and answering /health, not crash-loop.
        try:
            self._ensure_schema()
        except psycopg.Error:
            pass

    def _connect(self):
        return psycopg.connect(self.url, autocommit=True)

    def _ensure_schema(self):
        if self._schema_ready:
            return
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA)
        self._schema_ready = True

    def _run(self, sql, params=(), fetch=None):
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                if fetch == "one":
                    return cur.fetchone()
                if fetch == "all":
                    return cur.fetchall()

    def close(self):
        """Nothing is held open between calls."""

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
