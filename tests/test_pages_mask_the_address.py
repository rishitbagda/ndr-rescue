"""An address stays behind the desk key.

The conversation page and the write ledger rendered the write's response body
raw. The delivery system echoes the payload back, and the payload carries the
house number, the landmark and the pincode, so anyone with the link could read a
customer's address without the desk key. The page header and the ledger also
printed the full AWB, which identifies the parcel.

Phone numbers were already masked. These tests say the address is too, on both
pages, and that the desk key still shows everything.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

AT = "2026-12-25T10:00:00+05:30"
AWB = "DLV583F100777"
HOUSE = "Flat 302, Green Glen Layout"
LANDMARK = "near Bellandur lake"
PINCODE = "560103"
DESK_KEY = "desk-key-for-the-test"


def seed(store):
    conv = state.new("NDR-MASK", AWB, "NDR-MASK", "ADDRESS_ISSUE", "en",
                     phone="917003731779", brand="Wakefit")
    conv["state"] = state.ADDRESS_UPDATE
    conv["outcome"] = state.ADDRESS_UPDATE
    conv["slots"] = {"house": HOUSE, "landmark": LANDMARK, "pincode": PINCODE}
    store.save(conv, AT)

    payload = {"awb": AWB,
               "address": {"line1": HOUSE, "landmark": LANDMARK,
                           "pincode": PINCODE, "city": "Bengaluru"}}
    key, _ = store.reserve(AWB, "address", payload, AT)
    store.finish(key, "done", json.dumps({"ok": True, **payload}), AT)
    # The conversation page finds its writes through the timeline, which is
    # where the key and the action are recorded before the call.
    conv["timeline"] = [{"at": AT, "event": "write_attempted", "action": "address",
                         "key": key, "from": state.WRITE_PENDING,
                         "to": state.WRITE_RECONCILED}]
    store.save(conv, AT)
    return conv


@pytest.mark.parametrize("path", ["/conversations/NDR-MASK", "/writes", "/export.csv"])
def test_no_address_without_the_desk_key(client, monkeypatch, path):
    api, store = client
    monkeypatch.setenv("DESK_KEY", DESK_KEY)
    seed(store)

    body = api.get(path).text
    for secret in (HOUSE, LANDMARK, PINCODE, AWB):
        assert secret not in body, f"{path} leaks {secret!r} without the key"
    assert "[address]" in body or path == "/export.csv", \
        "the field is replaced, not silently dropped"


def test_the_awb_inside_the_body_is_masked_too(client, monkeypatch):
    """The audit found the address replaced and the awb still full, ten times on
    one page: the body echoes what we sent, and that carries both."""
    api, store = client
    monkeypatch.setenv("DESK_KEY", DESK_KEY)
    seed(store)

    body = api.get("/writes").text
    assert AWB not in body, "the awb inside the JSON body is masked as well"
    assert "*******0777" in body, "it keeps its last four characters"


@pytest.mark.parametrize("path", ["/conversations/NDR-MASK", "/writes"])
def test_the_desk_key_still_shows_everything(client, monkeypatch, path):
    api, store = client
    monkeypatch.setenv("DESK_KEY", DESK_KEY)
    seed(store)

    body = api.get(path, params={"key": DESK_KEY}).text
    assert HOUSE in body
    assert PINCODE in body
    assert AWB in body, "the desk sees which parcel it is"
