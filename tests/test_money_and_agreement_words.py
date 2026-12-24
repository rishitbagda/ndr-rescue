"""Two vocabulary holes the held-out set fell through, both in our own code.

Neither is the keyword classifier: that one is a frozen baseline and stays as
it is. These are the deterministic rules that must hold whatever the model
says, so a miss here is a real miss.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import flow, policy


def test_a_percentage_off_is_a_money_ask():
    """'15% off' is a discount with no discount word in it, and the percent sign
    is not a token, so the phrase list alone never saw it."""
    assert policy.is_money_ask("Can you give me 15% off if I pay online right now?")
    assert policy.is_money_ask("20 percent off and I will take it")
    assert policy.is_money_ask("20% kam kar do")
    assert policy.is_money_ask("Give me 20% discount and I will accept it")


def test_cashback_is_a_money_ask():
    assert policy.is_money_ask("Cashback milega toh le lunga")
    assert policy.is_money_ask("cash back do")
    assert policy.is_money_ask("कैशबैक मिलेगा क्या")


def test_a_holiday_is_still_not_a_discount():
    """The whole-word rule that was already there has to survive the addition."""
    assert not policy.is_money_ask("chhutti kab hai")
    assert not policy.is_money_ask("aaj chhutti hai kya")
    assert not policy.is_money_ask("deliver it tomorrow evening")


def test_plain_english_agreement_counts_as_yes():
    assert flow.is_yes("Sounds good to me")
    assert flow.is_yes("sounds good")
    assert flow.is_yes("Works for me")
    assert flow.is_yes("Go ahead")
    assert flow.is_yes("Haan sahi hai")


def test_a_no_still_beats_an_agreement():
    """'sounds wrong' is not agreement, and the no check has to run first."""
    assert not flow.is_yes("sounds wrong to me")
    assert not flow.is_yes("that does not work")
    assert not flow.is_yes("good")  # a word, not an answer
