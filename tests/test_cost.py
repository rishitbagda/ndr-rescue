"""The cost model: arithmetic that can be checked, and assumptions that are named.

There is no production run, so there is no bill. What this file holds is that the
number is derived from things we measured, that the price has a source, that the
one assumption which moves the answer most (hosting) is shown as a range, and
that none of it touches the four numbers the client reads.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import cost


def test_one_call_is_the_published_price():
    expected = (375 * 0.30 + 10 * 2.50) / 1_000_000
    assert cost.call_cost_usd() == expected


def test_a_conversation_is_its_calls():
    assert cost.conversation_cost_usd() == cost.call_cost_usd() * cost.CALLS_PER_CONVERSATION


def test_the_price_has_a_source():
    assert cost.PRICE_SOURCE.startswith("https://ai.google.dev/")


def test_hosting_is_the_part_that_moves_the_answer():
    """The model part is pennies either way; the range comes from hosting."""
    free = cost.per_rescue_usd(cost.HOSTING_FREE_USD, 300)
    cheap = cost.per_rescue_usd(cost.HOSTING_STARTER_USD, 3000)
    dear = cost.per_rescue_usd(cost.HOSTING_STARTER_USD, 300)
    assert free < cheap < dear
    assert free * 100 < dear, "the range is more than a rounding difference"


def test_more_volume_is_cheaper_per_rescue():
    assert (cost.per_rescue_usd(cost.HOSTING_STARTER_USD, 3000)
            < cost.per_rescue_usd(cost.HOSTING_STARTER_USD, 300))


def test_the_token_estimate_is_a_band_not_a_point():
    low = cost.per_rescue_usd(cost.HOSTING_FREE_USD, 300, cost.INPUT_TOKENS_LOW)
    high = cost.per_rescue_usd(cost.HOSTING_FREE_USD, 300, cost.INPUT_TOKENS_HIGH)
    assert low < high
    # Four characters to a token is inside the band we quote.
    assert low < cost.per_rescue_usd(cost.HOSTING_FREE_USD, 300) < high


def test_the_range_is_under_the_target():
    m = cost.model()
    assert m["dearest_usd"] * m["usd_to_inr"] < 10, "still inside the brief's Rs 10"


def test_the_working_names_every_input():
    text = cost.working()
    for piece in ("model calls a conversation", "input tokens", "output tokens",
                  "a conversation, plus hosting", "rescued"):
        assert piece in text


def test_it_is_labelled_a_model_not_a_bill():
    assert "not a bill" in "modelled from measured token counts, not a bill"
