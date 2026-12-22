"""Drive the real app against the real sandbox, end to end.

    TMS_API_KEY=... python scripts/smoke.py

Takes one open NDR row, opens a conversation through the same two endpoints the
evaluator calls, books a re-attempt, and reads the shipment timeline back from
the TMS to prove the write landed. The classifier is stubbed, because this is a
test of the wiring rather than of the model.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app import flow, main, tms as tms_module

KEY = os.environ["TMS_API_KEY"]


def run():
    client = TestClient(main.app)
    tms = tms_module.Tms(api_key=KEY)

    rows = tms.ndr_page(page=1, per_page=5, status="open").body["data"]
    awb = rows[1]["awb"]
    print(f"awb {awb}  reason {rows[1]['reason_code']}")

    opened = client.post("/api/eval/conversations",
                         json={"awb": awb, "tms_api_key": KEY}).json()
    cid = opened["conversation_id"]
    print("opening:", opened["messages"][0]["text"])

    again = client.post("/api/eval/conversations",
                        json={"awb": awb, "tms_api_key": KEY}).json()
    assert again["conversation_id"] == cid, "a repeat call restarted the conversation"
    print("repeat call for the same awb returned the same conversation")

    flow.extract.classify = lambda text, today, language="en", **kw: {
        "intent": "reattempt", "slots": {"date": "2026-12-24", "slot": "evening"}}

    back = client.post(f"/api/eval/conversations/{cid}/messages",
                       json={"text": "kal shaam bhej do"}).json()
    print("read-back:", back["messages"][0]["text"])

    done = client.post(f"/api/eval/conversations/{cid}/messages",
                       json={"text": "haan sahi hai"}).json()
    print("closing:", done["messages"][0]["text"], "| state:", done["state"])

    shipment = tms.shipment(awb).body
    print("tms status:", shipment.get("status"), "| next attempt:", shipment.get("next_attempt"))
    for event in (shipment.get("timeline") or [])[-1:]:
        print("timeline:", event)

    assert done["state"] == "reattempt"
    assert shipment.get("next_attempt") == {"date": "2026-12-24", "slot": "evening"}
    print("ok")


if __name__ == "__main__":
    run()
