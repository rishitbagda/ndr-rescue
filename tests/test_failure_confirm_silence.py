"""A read-back that is never answered: one reminder, then the desk.

M3 asks for one reminder when the customer does not reply. That existed for an
opening nobody answered, and did not exist for a read-back nobody answered: the
conversation sat in CONFIRM forever. Found by the internal second held-out set,
where 71 of 150 conversations ended at the read-back.

Silence is never a confirmation, so nothing here writes. The reminder is
persisted (the `reminded` flag survives a restart), it happens once, and the
timeout puts the conversation on the desk's queue instead of leaving it waiting.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, tms

AT = "2026-12-25T10:00:00+05:30"
LATER = "2026-12-25T13:00:00+05:30"
TODAY = dt.date(2026, 12, 25)


class RecordingTms:
    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"valid": True, "serviceable": True}, 1, True)

    def _write(self, name):
        self.calls.append(name)
        return tms.Result(200, {"ok": True}, 1, True)

    def reattempt(self, awb, payload, key):
        return self._write("reattempt")

    def address(self, awb, payload, key):
        return self._write("address")

    def payment_mode(self, awb, payload, key):
        return self._write("payment_mode")

    def rto(self, awb, payload, key):
        return self._write("rto")

    def opt_out(self, awb, key):
        return self._write("opt_out")


@pytest.fixture
def readback(monkeypatch):
    """A conversation that has just been read back and is waiting on a yes."""
    from app import extract, store as store_module

    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": "2026-12-26", "slot": "evening"}})

    st = store_module.Store(":memory:")
    fake = RecordingTms()
    conv = state.new("NDR-SILENT", "AWB-SILENT", "NDR-SILENT",
                     "CUSTOMER_NOT_REACHABLE", "hinglish",
                     phone="917003731779", payment_mode="COD")
    conv["state"] = state.AWAITING_REPLY
    st.save(conv, AT)
    conv, _ = flow.handle(st.load("NDR-SILENT"), "kal shaam bhej do", AT, st, fake,
                          TODAY)
    st.save(conv, AT)
    return st, fake, conv


def test_the_read_back_leaves_the_conversation_waiting_for_a_yes(readback):
    st, fake, conv = readback
    assert conv.get("awaiting_confirm") is True
    assert fake.calls == [], "nothing is written before the customer confirms"


def test_one_reminder_and_only_one(readback):
    st, fake, conv = readback
    conv, messages = flow.remind(st.load("NDR-SILENT"), LATER, st)
    st.save(conv, LATER)
    assert len(messages) == 1, "the reminder goes out"
    assert conv["reminded"] is True
    assert conv["state"] == state.REMINDER_SENT

    conv, messages = flow.remind(st.load("NDR-SILENT"), LATER, st)
    assert messages == [], "one reminder, not two"


def test_the_reminder_survives_a_restart(readback):
    st, fake, conv = readback
    conv, _ = flow.remind(st.load("NDR-SILENT"), LATER, st)
    st.save(conv, LATER)

    reloaded = st.load("NDR-SILENT")
    assert reloaded["reminded"] is True
    conv, messages = flow.remind(reloaded, LATER, st)
    assert messages == [], "a fresh process does not send a second reminder"


def test_silence_after_the_reminder_goes_to_the_desk(readback):
    from app import extras

    st, fake, conv = readback
    conv, _ = flow.remind(st.load("NDR-SILENT"), LATER, st)
    st.save(conv, LATER)
    conv, messages = flow.expire(st.load("NDR-SILENT"), LATER, st)
    st.save(conv, LATER)

    assert messages == [], "the machine says nothing more"
    assert conv["state"] == state.NO_REPLY
    assert conv.get("needs_person") is True, "the desk has it, not a black hole"
    assert fake.calls == [], "silence is not a confirmation"

    queue = extras.desk_queue(st.recent(50), st.recent_writes(50))
    assert [item["id"] for item in queue] == ["NDR-SILENT"]


def test_a_yes_after_the_reminder_still_writes(readback):
    st, fake, conv = readback
    conv, _ = flow.remind(st.load("NDR-SILENT"), LATER, st)
    st.save(conv, LATER)

    conv, messages = flow.handle(st.load("NDR-SILENT"), "haan sahi hai", LATER, st,
                                 fake, TODAY)
    st.save(conv, LATER)
    assert fake.calls == ["reattempt"], "the answer still books what was read back"
    assert conv["outcome"] == state.REATTEMPT
