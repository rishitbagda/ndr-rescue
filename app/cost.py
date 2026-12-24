"""What a rescued shipment costs, modelled from measured inputs.

There is no production run, so there is no bill to divide: this is a model, and
the dashboard says so. What is measured:

- how many model calls a conversation actually makes: 235 calls across the 300
  pilot conversations, counted by running the harness with the live answers
  cached, so it is the real shape of the traffic rather than a guess;
- how long the prompt and the reply are: the system prompt is 1,468 characters
  and a customer message averages 32, so an input is about 375 tokens at four
  characters to a token, and the JSON reply is about ten tokens;
- the published price of the model we use, per million tokens.

What is assumed, and what moves the answer most, is hosting: the blueprint's
free plan costs nothing and sleeps, a paid instance is about $7 a month, and
what that adds per conversation depends entirely on how many conversations a
month the service carries. That is why the figure is a range and not a number.
"""

# Published price for gemini-3.5-flash-lite, paid tier, USD per 1M tokens.
# https://ai.google.dev/gemini-api/docs/pricing (read 2026-12-24)
PRICE_INPUT_PER_M = 0.30
PRICE_OUTPUT_PER_M = 2.50
PRICE_SOURCE = "https://ai.google.dev/gemini-api/docs/pricing"

USD_TO_INR = 88.0            # a round rate; the rupee figure is indicative only

HOSTING_STARTER_USD = 7.0    # one paid instance, per month
HOSTING_FREE_USD = 0.0       # the blueprint's plan, which sleeps when idle

# Measured on the pilot pack, not assumed.
CALLS_PER_CONVERSATION = 235 / 300
INPUT_TOKENS = 375           # 1,468-character system prompt + a 32-character message
OUTPUT_TOKENS = 10           # the JSON object the model returns
RESCUES_PER_CONVERSATION = 183 / 300   # labels that ask for a re-attempt, address or prepaid

# The token estimate is a character count divided by four, which is the usual
# English approximation. Three and a half to four and a half characters per
# token is the honest band around it.
INPUT_TOKENS_LOW = 333
INPUT_TOKENS_HIGH = 429

VOLUMES = (300, 3000)        # conversations a month, the pilot's size and ten times it


def call_cost_usd(input_tokens=INPUT_TOKENS, output_tokens=OUTPUT_TOKENS):
    """One model call, at the published price."""
    return (input_tokens * PRICE_INPUT_PER_M
            + output_tokens * PRICE_OUTPUT_PER_M) / 1_000_000


def conversation_cost_usd(input_tokens=INPUT_TOKENS, output_tokens=OUTPUT_TOKENS):
    """One conversation's model spend: its calls times the cost of a call."""
    return call_cost_usd(input_tokens, output_tokens) * CALLS_PER_CONVERSATION


def per_rescue_usd(hosting_usd=HOSTING_FREE_USD, volume=VOLUMES[0],
                   input_tokens=INPUT_TOKENS, output_tokens=OUTPUT_TOKENS):
    """Model spend plus hosting for one conversation, divided by the rescues it
    is expected to produce."""
    hosting_per_conversation = hosting_usd / volume
    return ((conversation_cost_usd(input_tokens, output_tokens)
             + hosting_per_conversation) / RESCUES_PER_CONVERSATION)


def model():
    """The whole model, as the dashboard renders it: the working, then the range."""
    model_only = per_rescue_usd(HOSTING_FREE_USD, VOLUMES[0])
    cheapest = per_rescue_usd(HOSTING_STARTER_USD, VOLUMES[-1])
    dearest = per_rescue_usd(HOSTING_STARTER_USD, VOLUMES[0])
    token_low = per_rescue_usd(HOSTING_FREE_USD, VOLUMES[0],
                               INPUT_TOKENS_LOW, OUTPUT_TOKENS)
    token_high = per_rescue_usd(HOSTING_FREE_USD, VOLUMES[0],
                                INPUT_TOKENS_HIGH, OUTPUT_TOKENS)
    return {
        "call_usd": call_cost_usd(),
        "conversation_usd": conversation_cost_usd(),
        "calls_per_conversation": CALLS_PER_CONVERSATION,
        "input_tokens": INPUT_TOKENS,
        "output_tokens": OUTPUT_TOKENS,
        "price_input": PRICE_INPUT_PER_M,
        "price_output": PRICE_OUTPUT_PER_M,
        "price_source": PRICE_SOURCE,
        "rescue_rate": RESCUES_PER_CONVERSATION,
        "usd_to_inr": USD_TO_INR,
        "model_only_usd": model_only,
        "cheapest_usd": cheapest,
        "dearest_usd": dearest,
        "token_low_usd": token_low,
        "token_high_usd": token_high,
        "volumes": VOLUMES,
        "hosting_starter_usd": HOSTING_STARTER_USD,
    }


def working(m=None):
    """The derivation, in the words the dashboard shows."""
    m = m or model()
    return (
        f"{m['calls_per_conversation']:.2f} model calls a conversation "
        f"(235 calls over the 300 pilot conversations, counted, not assumed) "
        f"&times; ({m['input_tokens']} input tokens &times; ${m['price_input']:.2f}"
        f"/1M + {m['output_tokens']} output tokens &times; ${m['price_output']:.2f}"
        f"/1M) = ${m['conversation_usd']:.7f} a conversation, plus hosting, "
        f"divided by {m['rescue_rate']:.0%} of conversations rescued."
    )


def range_text(m=None):
    """The rupee figure as a range, because hosting is the part we cannot know."""
    m = m or model()
    low = m["cheapest_usd"] * m["usd_to_inr"]
    high = m["dearest_usd"] * m["usd_to_inr"]
    return f"Rs {low:.2f} to Rs {high:.2f}"
