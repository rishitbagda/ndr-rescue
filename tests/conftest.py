"""A client whose app reads a fresh in-memory store.

main.py builds its store at import time from the environment, so the environment
is set before the import and the store is replaced after it. Every page test
gets its own store, so one test cannot see another's rows.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_PATH", ":memory:")

    from fastapi.testclient import TestClient
    from app import main, store

    main.store = store.Store()
    return TestClient(main.app), main.store
