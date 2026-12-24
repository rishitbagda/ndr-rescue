"""The M5 metrics: contacted, resolved, rescued % and time to resolve.

They are the console's numbers, not the client's four, and the brief names them
by hand. Each is computed over something specific and the page says what: the
rescued percentage is over the customers we actually reached, because a customer
who never replied was never a chance to rescue anything.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import extras, state

AT = "2026-12-23T10:00:00+05:30"


def put(st, cid, state_name, outcome=None, turns=0):
    conv = state.new(cid, f"AWB-{cid}", cid, "CUSTOMER_NOT_REACHABLE", "hinglish")
    conv["state"] = state_name
    conv["outcome"] = outcome
    conv["turns"] = [{"at": AT, "customer": None if i == 0 else f"message {i}",
                      "replies": ["a reply"], "intent": None, "slots": {},
                      "guard": None, "note": "", "from": state_name,
                      "to": state_name} for i in range(turns)]
    st.save(conv, AT)
    return conv


def test_contacted_counts_conversations_where_the_customer_answered(client):
    api, st = client
    put(st, "NDR-A", state.REATTEMPT, state.REATTEMPT, turns=3)
    put(st, "NDR-B", state.AWAITING_REPLY, None, turns=1)   # only our opening
    numbers = extras.console_numbers(st.recent(50))
    assert numbers["total"] == 2
    assert numbers["contacted"] == 1


def test_resolved_excludes_a_conversation_a_person_holds(client):
    api, st = client
    put(st, "NDR-A", state.REATTEMPT, state.REATTEMPT, turns=2)
    put(st, "NDR-B", state.HUMAN_TAKEOVER, None, turns=2)
    numbers = extras.console_numbers(st.recent(50))
    assert numbers["resolved"] == 1


def test_rescued_percentage_is_over_the_customers_we_reached(client):
    api, st = client
    put(st, "NDR-A", state.REATTEMPT, state.REATTEMPT, turns=2)
    put(st, "NDR-B", state.RTO, state.RTO, turns=2)
    put(st, "NDR-C", state.AWAITING_REPLY, None, turns=1)   # never answered
    numbers = extras.console_numbers(st.recent(50))
    assert numbers["contacted"] == 2
    assert numbers["rescued"] == 1
    assert numbers["rescued_rate"] == 0.5, "one of the two we reached, not one of three"


def test_the_page_shows_the_block_and_what_each_metric_is_over(client):
    api, st = client
    put(st, "NDR-A", state.REATTEMPT, state.REATTEMPT, turns=2)
    body = api.get("/dashboard").text
    assert "The console's own metrics" in body
    for label in ("Contacted", "Resolved", "Rescued %", "Time to resolve"):
        assert label in body
    assert "rescued &divide; contacted" in body
    assert "a customer who never replied was never a chance to rescue anything" in body


def test_demo_rows_are_not_in_the_console_metrics(client):
    api, st = client
    put(st, "NDR-A", state.REATTEMPT, state.REATTEMPT, turns=2)
    api.post("/conversations/demo")
    numbers = extras.console_numbers(
        [row for row in st.recent(50)
         if not extras.is_demo(extras.payload_of(row))])
    assert numbers["total"] == 1, "the demo rows were filtered before counting"
