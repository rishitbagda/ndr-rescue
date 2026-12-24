"""The address turn is read here, without a model, and it was read as if every
language put the marker before the landmark.

English and Hinglish do ("near the temple", "mandir ke paas"); Hindi and Tamil
put it after ("मंदिर के पास", "கோவில் அருகில்"). Reading only the English order
took the words after the marker, which for those customers is the pincode, so
the landmark written to the delivery system was their own pincode. Nothing
tested `parse_address` at all until this file.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extract, flow, policy, state, tms

TODAY = dt.date(2026, 12, 22)
AT = "2026-12-22T12:00:00+05:30"


def test_a_tamil_landmark_before_the_marker_is_the_place():
    got = policy.parse_address("என் வீட்டு எண் 42, காந்தி தெரு, கோவில் அருகில், 641001")
    assert got["landmark"] == "கோவில்", "the temple, not the pincode"
    assert got["pincode"] == "641001"


def test_a_tamil_landmark_after_the_marker_still_works():
    got = policy.parse_address("12, மெயின் ரோடு, அருகில் பள்ளி, 600042")
    assert got["landmark"] == "பள்ளி"
    assert got["pincode"] == "600042"


def test_a_hindi_landmark_before_the_marker():
    got = policy.parse_address("मेरा घर 42, गांधी नगर, मंदिर के पास, 110001")
    assert got["landmark"] == "मंदिर"
    assert got["pincode"] == "110001"


def test_a_hinglish_landmark_before_the_marker():
    got = policy.parse_address("42, Gandhi Nagar, mandir ke paas, 110001")
    assert got["landmark"] == "mandir"
    assert got["pincode"] == "110001"


def test_english_is_unchanged():
    got = policy.parse_address("Flat 3B, Anna Nagar, near the temple, 600040")
    assert got["house"] == "Flat 3B"
    assert got["landmark"] == "the temple"
    assert got["pincode"] == "600040"


def test_a_label_still_reads_what_follows_it():
    got = policy.parse_address("12 Main Road, landmark: school, 600042")
    assert got["landmark"] == "school"


def test_a_pincode_is_never_a_landmark():
    got = policy.parse_address("12, Main Road, 600042")
    assert "landmark" not in got
    assert got["pincode"] == "600042"


# --- the decision path --------------------------------------------------------

NDR = {
    "ndr_id": "NDRADDR0001",
    "awb": "DLVADDR10000",
    "brand": "Wakefit",
    "reason_code": "ADDRESS_ISSUE",
    "cod_amount": 399,
    "customer": {"name": "Meena", "phone": "9167021521", "preferred_language": None},
    "address": {"line1": "12, Gandhi Street", "city": "Chennai", "pincode": "600042"},
}


class RecordingTms:
    def __init__(self):
        self.payloads = []

    def shipment(self, awb):
        return tms.Result(200, {"status": "in_transit"}, 1, True)

    def serviceable(self, pincode):
        return tms.Result(200, {"serviceable": True}, 1, True)

    def _write(self, awb, payload, key):
        self.payloads.append((awb, payload, key))
        return tms.Result(200, {"ok": True}, 1, True)

    reattempt = _write
    address = _write
    payment_mode = _write
    rto = _write

    def opt_out(self, awb, key):
        return self._write(awb, {}, key)


def test_a_tamil_address_turn_writes_the_place_as_the_landmark(client, monkeypatch):
    api, st = client
    provider = RecordingTms()
    answers = iter([{"intent": "address_update", "slots": {}}] * 4)
    monkeypatch.setattr(extract, "classify", lambda *a, **k: next(answers))

    conv, _ = flow.start(NDR, AT, st, provider, TODAY)
    assert conv["language"] == "ta", "Chennai opens in Tamil"
    conv, replies = flow.handle(
        conv, "என் வீட்டு எண் 42, காந்தி தெரு, கோவில் அருகில், 641001",
        AT, st, provider, TODAY)

    # Read locally, then read back to the customer in Tamil before it is written.
    assert conv["slots"]["landmark"] == "கோவில்"
    assert "கோவில்" in replies[0] and "641001" in replies[0]
    assert provider.payloads == [], "nothing is written before the customer confirms"

    conv, _ = flow.handle(conv, "ஆம், சரி", AT, st, provider, TODAY)
    assert conv["state"] == state.ADDRESS_UPDATE
    assert len(provider.payloads) == 1
    address = provider.payloads[0][1]
    assert address["landmark"] == "கோவில்", "the place, not the pincode"
    assert address["pincode"] == "641001"
    assert address["city"] == "Chennai"
