"""Case 7: two customers' conversations interleaved.

Two customers messaging at once must not see each other's state. The store is
shared, the model is shared, and the process is one: everything that belongs to a
conversation has to be in the conversation, not in a module-level variable, or one
customer's address ends up on the other's shipment.

Interleaved turn by turn, and then genuinely in parallel, which is how it will
happen on a real evening.
"""
import datetime as dt
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, state, store as store_module, tms

AT = "2026-12-23T10:00:00+05:30"
TODAY = dt.date(2026, 12, 23)


class StubTms:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit", "timeline": []}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, name, awb, payload, key):
        with self.lock:
            self.calls.append({"action": name, "awb": awb, "payload": payload})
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


def ndr(awb, ndr_id, phone, city, pincode):
    return {
        "ndr_id": ndr_id, "awb": awb, "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE", "cod_amount": 399,
        "payment_mode": "COD",
        "customer": {"name": "customer", "phone": phone,
                     "preferred_language": None},
        "address": {"line1": "x", "city": city, "pincode": pincode},
    }


@pytest.fixture
def two(monkeypatch):
    """Two conversations, two customers, one store, one model."""
    monkeypatch.setattr(extract, "classify",
                        lambda text, today, language="en", **kw: {
                            "intent": "reattempt",
                            "slots": {"date": "2026-12-24", "slot": "evening"}})
    st = store_module.Store(":memory:")
    fake = StubTms()
    first, _ = flow.start(ndr("AWB-A", "NDR-A", "917003731779", "Mumbai", "400001"),
                          AT, st, fake, TODAY)
    second, _ = flow.start(ndr("AWB-B", "NDR-B", "919812345678", "Patna", "800001"),
                           AT, st, fake, TODAY)
    return st, fake, first, second


def test_turns_taken_in_turn_do_not_leak(two):
    st, fake, first, second = two
    first, _ = flow.handle(first, "kal shaam bhej do", AT, st, fake, TODAY)
    second, _ = flow.handle(second, "kal shaam bhej do", AT, st, fake, TODAY)
    first, _ = flow.handle(first, "haan sahi hai", AT, st, fake, TODAY)
    second, _ = flow.handle(second, "haan sahi hai", AT, st, fake, TODAY)

    assert first["awb"] == "AWB-A" and second["awb"] == "AWB-B"
    assert first["phone"] == "917003731779"
    assert second["phone"] == "919812345678"
    assert first["city"] == "Mumbai" and second["city"] == "Patna"
    assert first["state"] == second["state"] == state.REATTEMPT

    writes = {call["awb"]: call for call in fake.calls}
    assert set(writes) == {"AWB-A", "AWB-B"}
    assert len(fake.calls) == 2, "one write each, none doubled"
    assert st.load("NDR-A")["phone"] == "917003731779"
    assert st.load("NDR-B")["phone"] == "919812345678"


def test_turns_taken_in_parallel_do_not_leak(two):
    st, fake, first, second = two
    errors = []

    def run(conv, text, confirm):
        try:
            mine, _ = flow.handle(conv, text, AT, st, fake, TODAY)
            mine, _ = flow.handle(mine, confirm, AT, st, fake, TODAY)
        except Exception as error:  # noqa: BLE001 - the failure is the point
            errors.append(error)

    threads = [threading.Thread(target=run, args=(first, "kal shaam bhej do",
                                                  "haan sahi hai")),
               threading.Thread(target=run, args=(second, "kal shaam bhej do",
                                                  "haan sahi hai"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(fake.calls) == 2
    assert {call["awb"] for call in fake.calls} == {"AWB-A", "AWB-B"}
    assert st.load("NDR-A")["state"] == state.REATTEMPT
    assert st.load("NDR-B")["state"] == state.REATTEMPT
    # Each conversation kept its own customer.
    assert st.load("NDR-A")["phone"] == "917003731779"
    assert st.load("NDR-B")["phone"] == "919812345678"
    assert st.load("NDR-A")["city"] == "Mumbai"
    assert st.load("NDR-B")["city"] == "Patna"
