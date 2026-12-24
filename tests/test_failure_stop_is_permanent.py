"""Case 5: STOP, then another message from the same number.

An opt-out is the one thing a customer can say that outlives the conversation. It
is written to the delivery system and kept on the suppression list, and every
later conversation for that number starts by reading that list and staying quiet.

The test that matters is the last one: a restart. The list is in the store, not in
memory, so a redeploy does not make the service forget that someone asked it to
stop.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, state, store as store_module, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)
PHONE = "917003731779"


class StubTms:
    def __init__(self):
        self.calls = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, *args):
        self.calls.append(name)
        return tms.Result(200, {"ok": True}, 1, True)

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


def ndr(awb, ndr_id, phone=PHONE):
    return {
        "ndr_id": ndr_id, "awb": awb, "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE", "cod_amount": 399,
        "payment_mode": "COD",
        "customer": {"name": "Kavya", "phone": phone,
                     "preferred_language": None},
        "address": {"line1": "x", "city": "Mumbai", "pincode": "400001"},
    }


@pytest.fixture
def st(tmp_path, monkeypatch):
    from app import extract
    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "unknown", "slots": {}})
    return store_module.Store(str(tmp_path / "stop.db"))


def test_a_stop_writes_the_opt_out_and_suppresses_the_number(st):
    fake = StubTms()
    conv, messages = flow.start(ndr("AWB-STOP-1", "NDR-STOP-1"), AT, st, fake, TODAY)
    conv, messages = flow.handle(conv, "STOP", AT, st, fake, TODAY)

    assert conv["state"] == state.OPT_OUT
    assert fake.calls == ["opt_out"]
    assert st.is_suppressed(PHONE)


def test_a_later_conversation_for_the_same_number_says_nothing(st):
    fake = StubTms()
    conv, messages = flow.start(ndr("AWB-STOP-1", "NDR-STOP-1"), AT, st, fake, TODAY)
    flow.handle(conv, "STOP", AT, st, fake, TODAY)
    fake.calls.clear()

    # A different shipment, a different conversation, the same customer.
    later, messages = flow.start(ndr("AWB-STOP-2", "NDR-STOP-2"), AT, st, fake, TODAY)
    assert later["state"] == state.SUPPRESSED
    assert messages == [], "no opening message, no reminder, nothing"
    assert fake.calls == [], "not even a shipment lookup was needed"

    # And a message from them does not wake it up either.
    later, messages = flow.handle(later, "kal bhej do", AT, st, fake, TODAY)
    assert messages == []
    assert later["state"] == state.SUPPRESSED


def test_the_stop_survives_a_restart(tmp_path, st):
    fake = StubTms()
    conv, messages = flow.start(ndr("AWB-STOP-3", "NDR-STOP-3"), AT, st, fake, TODAY)
    flow.handle(conv, "STOP", AT, st, fake, TODAY)
    st.close()

    restarted = store_module.Store(str(tmp_path / "stop.db"))
    assert restarted.is_suppressed(PHONE)
    later, messages = flow.start(ndr("AWB-STOP-4", "NDR-STOP-4"), AT, restarted,
                                 fake, TODAY)
    assert later["state"] == state.SUPPRESSED
    assert messages == []
    restarted.close()


def test_a_different_number_is_unaffected(st):
    fake = StubTms()
    conv, messages = flow.start(ndr("AWB-STOP-5", "NDR-STOP-5"), AT, st, fake, TODAY)
    flow.handle(conv, "STOP", AT, st, fake, TODAY)

    other, messages = flow.start(ndr("AWB-OTHER", "NDR-OTHER", phone="919812345678"),
                                 AT, st, fake, TODAY)
    assert other["state"] == state.AWAITING_REPLY
    assert messages
