import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import state

AT = "2026-12-22T12:00:00+05:30"


def fresh():
    return state.new("CONV001", "DLVSAMPLE100000", "NDRSAMPLE00001",
                     "ADDRESS_ISSUE", "en")


def test_happy_path_reaches_a_write():
    c = fresh()
    c = state.advance(c, "ingest", AT)
    c = state.advance(c, "eligible", AT)
    c = state.advance(c, "opened", AT)
    c = state.advance(c, "customer_message", AT)
    c = state.advance(c, "needs_slots", AT)
    c = state.advance(c, "slots_valid", AT)
    c = state.advance(c, "confirmed", AT)
    assert state.may_write(c)          # this is the write point
    c = state.advance(c, "write_attempted", AT)
    c = state.advance(c, "reconciled", AT, outcome=state.ADDRESS_UPDATE)

    assert c["state"] == state.ADDRESS_UPDATE
    assert not state.may_write(c)      # finished; nothing left to write
    assert state.is_final(c)
    assert len(c["timeline"]) == 9


def test_suppressed_stops_before_any_message():
    c = state.advance(fresh(), "ingest", AT)
    c = state.advance(c, "suppress", AT)
    assert c["state"] == state.SUPPRESSED
    assert not state.may_write(c)


def test_illegal_move_raises():
    c = fresh()
    try:
        state.advance(c, "confirmed", AT)  # cannot confirm from INGESTED
    except state.IllegalTransition:
        return
    raise AssertionError("expected IllegalTransition")


def test_end_state_is_terminal():
    c = state.advance(fresh(), "ingest", AT)
    c = state.advance(c, "suppress", AT)
    try:
        state.advance(c, "ingest", AT)
    except state.IllegalTransition:
        return
    raise AssertionError("expected IllegalTransition")


def test_ending_without_an_outcome_is_refused():
    c = fresh()
    c = state.advance(c, "ingest", AT)
    c = state.advance(c, "eligible", AT)
    c = state.advance(c, "opened", AT)
    c = state.advance(c, "customer_message", AT)
    try:
        state.advance(c, "resolved", AT)  # no outcome passed
    except state.IllegalTransition:
        return
    raise AssertionError("expected IllegalTransition")


def test_advance_does_not_mutate_the_input():
    c = fresh()
    before = c["state"]
    state.advance(c, "ingest", AT)
    assert c["state"] == before


def test_handoff_reachable_from_every_active_state():
    for s in (state.INGESTED, state.ELIGIBILITY, state.OPENING_SENT,
              state.AWAITING_REPLY, state.CLASSIFY, state.COLLECT,
              state.CONFIRM, state.WRITE_PENDING, state.WRITE_RECONCILED,
              state.REMINDER_SENT):
        assert "handoff" in state.TRANSITIONS[s], s


def test_may_write_is_true_only_at_the_write_point():
    c = fresh()
    c = state.advance(c, "ingest", AT)
    c = state.advance(c, "eligible", AT)
    c = state.advance(c, "opened", AT)
    c = state.advance(c, "customer_message", AT)
    assert not state.may_write(c)
    c = state.advance(c, "write", AT, outcome=state.REATTEMPT)
    assert state.may_write(c)
    c = state.advance(c, "write_attempted", AT)
    assert not state.may_write(c)


def test_a_writing_outcome_cannot_be_resolved_directly():
    """A single classification must not be able to book a courier."""
    c = fresh()
    c = state.advance(c, "ingest", AT)
    c = state.advance(c, "eligible", AT)
    c = state.advance(c, "opened", AT)
    c = state.advance(c, "customer_message", AT)
    for outcome in (state.REATTEMPT, state.ADDRESS_UPDATE, state.PREPAID,
                    state.RTO, state.OPT_OUT):
        try:
            state.advance(c, "resolved", AT, outcome=outcome)
        except state.IllegalTransition:
            continue
        raise AssertionError(f"{outcome} reached an end state without a write gate")


def test_a_non_writing_outcome_resolves_directly():
    c = fresh()
    c = state.advance(c, "ingest", AT)
    c = state.advance(c, "eligible", AT)
    c = state.advance(c, "opened", AT)
    c = state.advance(c, "customer_message", AT)
    for outcome in state.NO_WRITE_OUTCOMES:
        if outcome == state.SUPPRESSED:
            continue
        assert state.advance(c, "resolved", AT, outcome=outcome)["state"] == outcome
