"""Case 2: the delivery system accepts the write and the response never arrives.

The dangerous move is to retry: a retry on a write that landed is a second
delivery attempt. So the write is saved before it is sent, the key is derived
from the request, and a lost response is recorded as unknown rather than as
failure. A person then sees it in the queue, and the ledger and the timeline
carry the same key, so the retry - when a person makes it - is safe.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state, tms

AT = "2026-12-23T10:00:00+05:30"


class LostResponseTms:
    """Accepts the write, then loses the response. Counts the calls, so a retry
    into a duplicate is visible as a second call."""

    def __init__(self, raise_instead=False):
        self.calls = []
        self.raise_instead = raise_instead

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, *args):
        self.calls.append(name)
        if self.raise_instead:
            raise httpx_read_timeout()
        # The call reached the delivery system. We simply never saw the answer.
        return tms.Result(None, None, 1, known=False)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt", awb, payload, key)

    def address(self, awb, payload, key):
        return self._write("address", awb, payload, key)

    def payment_mode(self, awb, payload, key):
        return self._write("prepaid", awb, payload, key)

    def rto(self, awb, payload, key):
        return self._write("rto", awb, payload, key)

    def opt_out(self, awb, key):
        return self._write("opt_out", awb, key)


def httpx_read_timeout():
    """The kind of error a socket raises, not one the client turns into a
    Result: this is the path where the code has to catch it itself."""
    return RuntimeError("read timed out")


@pytest.fixture
def run(monkeypatch):
    from app import extract, flow, store as store_module

    def go(raise_instead=False, phone="917003731779"):
        st = store_module.Store(":memory:")
        fake = LostResponseTms(raise_instead=raise_instead)
        tomorrow = dt.date(2026, 12, 24)
        monkeypatch.setattr(extract, "classify",
                            lambda text, today, language="en", **kw: {
                                "intent": "reattempt",
                                "slots": {"date": tomorrow.isoformat(),
                                          "slot": "evening"}})
        conv = state.new("NDR-LOST", "AWB-LOST", "NDR-LOST",
                         "CUSTOMER_NOT_REACHABLE", "hinglish", phone=phone,
                         payment_mode="COD")
        conv["state"] = state.AWAITING_REPLY
        conv, _ = flow.handle(conv, "kal shaam bhej do", AT, st, fake,
                              dt.date(2026, 12, 23))
        conv, messages = flow.handle(conv, "haan sahi hai", AT, st, fake,
                                     dt.date(2026, 12, 23))
        return conv, messages, st, fake

    return go


def test_a_lost_response_is_unknown_not_a_failure_and_not_a_retry(run):
    conv, messages, st, fake = run()

    assert conv["state"] == state.HUMAN_TAKEOVER
    # The intent stays on the record, because it is what the customer asked for.
    # What must not be claimed is that it happened: the state is a handoff and
    # the ledger says unknown, which is what the dashboard now reads.
    assert conv["outcome"] == state.REATTEMPT
    assert fake.calls == ["reattempt"], "one attempt, never a second"
    assert messages, "the customer is still answered"
    assert "book" not in messages[0].lower()

    rows = st.recent_writes(50)
    assert len(rows) == 1
    assert rows[0]["status"] == "unknown"


def test_the_ledger_and_the_timeline_carry_the_same_key(run):
    """A person retrying by hand needs the key from the timeline to be the key in
    the ledger, or the retry is a second write."""
    conv, messages, st, fake = run()
    timeline_key = [entry["key"] for entry in conv["timeline"]
                    if entry.get("event") == "write_attempted"][-1]
    ledger_key = st.recent_writes(50)[0]["key"]
    assert timeline_key == ledger_key


def test_the_unknown_write_is_on_the_queue(run):
    from app import extras
    conv, messages, st, fake = run()
    queue = extras.desk_queue(st.recent(50), st.recent_writes(50))
    assert [item["id"] for item in queue] == ["NDR-LOST"]
    assert "did not confirm" in queue[0]["reason"]


def test_a_client_that_raises_is_also_an_unknown_write(run):
    """Not every failure comes back as a Result. A raise must not take the
    request down with the key saved and the customer unanswered."""
    conv, messages, st, fake = run(raise_instead=True)

    assert conv["state"] == state.HUMAN_TAKEOVER
    assert fake.calls == ["reattempt"]
    assert st.recent_writes(50)[0]["status"] == "unknown"
    assert messages


def test_an_unknown_write_is_not_counted_as_a_rescue(run):
    """The dashboard said rescued for a write nobody knows the result of, because
    the intent is on the conversation and the state is a handoff."""
    from app import extras
    conv, messages, st, fake = run()
    numbers = extras.dashboard_numbers(st.recent(50))
    assert numbers["rescued"] == 0
    assert numbers["to_human"] == 1
