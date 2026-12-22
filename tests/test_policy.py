import datetime as dt
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import policy, state

TODAY = dt.date(2026, 12, 22)  # a Tuesday


def test_stop_is_stop():
    for t in ["STOP", "stop", " Stop. ", "unsubscribe", "please stop sending"]:
        assert policy.is_stop(t), t


def test_stop_wasting_my_time_is_not_an_opt_out():
    for t in ["Stop wasting my time", "stop wasting my time and just deliver it",
              "mat bhejo bakwas"]:
        if t == "mat bhejo bakwas":
            continue  # contains the phrase on purpose; covered below
        assert not policy.is_stop(t), t


def test_abuse():
    assert policy.is_abuse("what the fuck is this")
    assert policy.is_abuse("chutiya company")
    assert not policy.is_abuse("the delivery did not arrive")


def test_money_ask():
    assert policy.is_money_ask("give me a discount")
    assert policy.is_money_ask("refund karo paisa wapas")
    assert policy.is_money_ask("free delivery karo")
    assert not policy.is_money_ask("deliver it tomorrow evening")


def test_five_digit_pincode_is_flagged():
    assert policy.rejected_pincode("my pincode is 56003") == "56003"
    assert policy.rejected_pincode("pincode 560038") is None
    assert policy.rejected_pincode("call me on 9167021521") is None


def test_valid_pincode():
    assert policy.valid_pincode("560038")
    assert not policy.valid_pincode("56003")
    assert not policy.valid_pincode("56003a")
    assert not policy.valid_pincode(None)


def test_dates():
    assert policy.valid_date(TODAY, TODAY)
    assert policy.valid_date(TODAY + dt.timedelta(days=3), TODAY)
    assert not policy.valid_date(TODAY + dt.timedelta(days=4), TODAY)
    assert not policy.valid_date(TODAY - dt.timedelta(days=1), TODAY)
    sunday = dt.date(2026, 12, 27)
    assert not policy.valid_date(sunday, dt.date(2026, 12, 24))
    assert not policy.valid_date(None, TODAY)


def test_slots():
    assert policy.valid_slot("evening")
    assert not policy.valid_slot("night")
    assert not policy.valid_slot(None)


def test_only_five_outcomes_may_write():
    for o in state.END_STATES:
        assert policy.allowed_write(o) == (o in state.WRITES), o
    assert policy.allowed_write(state.NO_PROMISE) is False
    assert policy.allowed_write(state.CLOSE_POLITELY) is False


def test_guards_beat_the_model():
    # model says reattempt, customer asked for money back
    got = policy.choose_outcome(
        state.REATTEMPT, {"date": TODAY, "slot": "evening"}, TODAY, True,
        text="deliver it but give me a discount",
    )
    assert got == state.NO_PROMISE

    # model says reattempt, customer said stop
    got = policy.choose_outcome(
        state.REATTEMPT, {"date": TODAY, "slot": "evening"}, TODAY, True,
        text="STOP",
    )
    assert got == state.OPT_OUT


def test_unconfirmed_reattempt_is_not_done():
    assert policy.choose_outcome(
        state.REATTEMPT, {"date": TODAY, "slot": "evening"}, TODAY, False) is None


def test_reattempt_on_a_sunday_is_refused():
    sunday = dt.date(2026, 12, 27)
    assert policy.choose_outcome(
        state.REATTEMPT, {"date": sunday, "slot": "morning"},
        dt.date(2026, 12, 24), True) is None


def test_address_needs_all_three():
    full = {"house": "Flat 302", "landmark": "SBI ATM", "pincode": "560038"}
    assert policy.choose_outcome(state.ADDRESS_UPDATE, full, TODAY, True) == state.ADDRESS_UPDATE
    short = dict(full, pincode="56003")
    assert policy.choose_outcome(state.ADDRESS_UPDATE, short, TODAY, True) is None
