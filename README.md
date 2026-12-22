# NDR rescue

Automated WhatsApp follow-up for failed deliveries. When a courier attempt fails,
the customer gets one message in their own language, the conversation resolves
what they want, and the delivery management system is updated. Anything the code
is not sure about goes to a human.

## The idea in one line

The model reads; the code acts. A language model turns a customer's message into
an intent and a few slots, and that is all it does. Every state transition, every
validation and every write to the delivery system is deterministic Python. No
model output can book a Sunday, accept a truncated pincode or promise a refund.

## Layout

    app/state.py      the state machine: states, events, legal moves
    app/policy.py     the hard rules: STOP, abuse, money, dates, pincode
    app/extract.py    the only file that calls a model
    app/reply.py      every customer-facing string
    app/tms.py        the delivery-system client: retry, idempotency, pagination
    app/store.py      SQLite: conversations, writes, saved idempotency keys
    app/main.py       HTTP routes

    data/pilot/       the 300 labelled conversations and 2,000 NDR events
    eval/run.py       replays data/pilot and scores the outcome
    tests/            pure-function tests, no network
    docs/DESIGN.md    why it is split this way

## Reading order

`state.py`, then `policy.py`. Those two are the whole design and they take about
five minutes. Everything else is plumbing around them.

## Running the tests

    pip install -r requirements.txt
    pytest -q

No network, no database, no API key needed.

## The five things that may be written

    reattempt        a new delivery date and slot
    address_update   a corrected address
    prepaid          customer pays online instead of cash
    rto              return to origin
    opt_out          customer asked to stop being messaged

Nothing else touches the delivery system. `no_promise`, `close_politely`,
`redirect`, `no_reply` and `suppressed` record an outcome and write nothing.
