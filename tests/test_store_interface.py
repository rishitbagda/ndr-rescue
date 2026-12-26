"""The two stores answer the same calls.

There are two backends: SQLite for tests and a clone, Postgres on the host. The
app picks one at import time from DATABASE_URL, so a method that exists on one
and not the other is invisible to the test suite and a 500 in production - which
is exactly what happened when `delete()` was added to the SQLite store alone:
the demo reset and the play page's slot reuse broke on the deployed site while
381 tests stayed green.

So the interface is asserted, not assumed. Anything a page may call has to exist
on both, and the next method added to either fails here until the other has it.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pg import PgStore
from app.store import Store


def public_methods(cls):
    return {name for name in dir(cls)
            if not name.startswith("_") and callable(getattr(cls, name))}


def test_both_stores_expose_the_same_methods():
    sqlite = public_methods(Store)
    postgres = public_methods(PgStore)

    assert sqlite - postgres == set(), (
        "these exist on the SQLite store and not on Postgres: "
        f"{sorted(sqlite - postgres)}")
    assert postgres - sqlite == set(), (
        "these exist on Postgres and not on the SQLite store: "
        f"{sorted(postgres - sqlite)}")


def test_the_store_the_page_needs_is_on_both():
    """Named one by one as well, because a test that only compares sets passes
    happily when both stores are missing the same method."""
    for name in ("save", "load", "delete", "recent", "reserve", "bump",
                 "finish", "get_write", "recent_writes", "writes_for",
                 "save_key", "key_for", "suppress", "suppressions",
                 "is_suppressed", "ping", "close"):
        assert hasattr(Store, name), f"the SQLite store has no {name}"
        assert hasattr(PgStore, name), f"the Postgres store has no {name}"
