"""The delivery management system client.

The sandbox is slow and rate-limited, and a double-booked re-attempt gets a
courier penalised. So this file does three things carefully and nothing else:
it paces requests, it retries the right failures, and it never invents an
idempotency key. The key always arrives from store.py, which saved it before
the call, so a retry after a crash sends the same key and the same body.

A response we never received is not a failure. It is unknown, and unknown gets
read back from the shipment timeline rather than retried blindly.
"""

import json
import os
import random
import time

import httpx

RETRY_STATUSES = (500, 502, 503, 504)
MAX_RETRIES = 5


class Result:
    """What came back, and whether we know what happened."""

    def __init__(self, status, body, attempts, known):
        self.status = status
        self.body = body
        self.attempts = attempts
        self.known = known

    @property
    def ok(self):
        return self.known and 200 <= self.status < 300

    def __repr__(self):
        return f"<Result {self.status} attempts={self.attempts} known={self.known}>"


class RateLimiter:
    """A simple per-minute bucket. The sandbox allows about 30 a minute."""

    def __init__(self, per_minute=28):
        self.per_minute = per_minute
        self.window_start = time.monotonic()
        self.used = 0

    def take(self, sleep=time.sleep):
        now = time.monotonic()
        if now - self.window_start >= 60:
            self.window_start = now
            self.used = 0
        if self.used >= self.per_minute:
            wait = 60 - (now - self.window_start) + 0.025
            sleep(wait)
            self.window_start = time.monotonic()
            self.used = 0
        self.used += 1


class NotConfigured(Exception):
    """A variable the service cannot run without is missing.

    Raised instead of KeyError so the request that needed it answers with a
    sentence naming the variable, rather than a 500 and a traceback in a log
    nobody is reading during a demo.
    """


class Tms:
    def __init__(self, base_url=None, api_key=None, client=None,
                 per_minute=28, sleep=time.sleep):
        resolved_url = base_url or os.environ.get("TMS_BASE_URL")
        if not resolved_url:
            raise NotConfigured(
                "TMS_BASE_URL is not set. Copy .env.example to .env and fill it "
                "in, or set TMS_BASE_URL in the environment.")
        self.base_url = resolved_url.rstrip("/")

        resolved_key = api_key or os.environ.get("TMS_API_KEY")
        if not resolved_key:
            raise NotConfigured(
                "TMS_API_KEY is not set. Send it as tms_api_key on the request, "
                "or set TMS_API_KEY in the environment.")
        self.api_key = resolved_key
        self.client = client or httpx.Client(timeout=15.0)
        self.limiter = RateLimiter(per_minute)
        self.sleep = sleep

    # --- the one request path --------------------------------------------

    def request(self, method, path, body=None, idempotency_key=None):
        headers = {"authorization": f"Bearer {self.api_key}"}
        if body is not None:
            headers["content-type"] = "application/json"
        if idempotency_key:
            headers["idempotency-key"] = idempotency_key

        attempts = 0
        while True:
            attempts += 1
            self.limiter.take(self.sleep)
            try:
                response = self.client.request(
                    method, self.base_url + path, headers=headers,
                    content=None if body is None else json.dumps(body),
                )
            except httpx.HTTPError:
                if attempts > MAX_RETRIES:
                    return Result(None, None, attempts, known=False)
                self.sleep(self._backoff(attempts))
                continue

            if response.status_code == 429:
                if attempts > MAX_RETRIES:
                    return Result(429, None, attempts, known=False)
                self.sleep(self._retry_after(response, attempts))
                continue

            if response.status_code in RETRY_STATUSES:
                if attempts > MAX_RETRIES:
                    return Result(response.status_code, None, attempts, known=False)
                self.sleep(self._backoff(attempts))
                continue

            return Result(response.status_code, _json(response), attempts, known=True)

    def _backoff(self, attempt):
        return min(0.4 * 2 ** attempt + random.random() * 0.3, 10.0)

    def _retry_after(self, response, attempt):
        header = response.headers.get("retry-after")
        try:
            seconds = float(header)
        except (TypeError, ValueError):
            return 2.0 * attempt
        return max(seconds, 0) + 0.25

    # --- reads ------------------------------------------------------------

    def ndr_page(self, page=1, per_page=50, **filters):
        params = {"page": page, "per_page": per_page, **filters}
        query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
        return self.request("GET", f"/v1/ndr?{query}")

    def all_ndr(self, **filters):
        """Every NDR row, following next_page. Never assumes a page count."""
        page = 1
        while True:
            result = self.ndr_page(page=page, **filters)
            if not result.ok:
                raise RuntimeError(f"ndr page {page}: {result}")
            for row in result.body.get("data", []):
                yield row
            page = result.body.get("next_page")
            if not page:
                return

    def shipment(self, awb):
        return self.request("GET", f"/v1/shipments/{awb}")

    def serviceable(self, pincode):
        """A pincode check is mandatory before an address update is written."""
        return self.request("GET", f"/v1/pincodes/{pincode}")

    # --- writes -----------------------------------------------------------
    # Every one of these requires a key. There is no default.

    def reattempt(self, awb, payload, key):
        return self.request("POST", f"/v1/shipments/{awb}/reattempt", payload, key)

    def address(self, awb, payload, key):
        return self.request("POST", f"/v1/shipments/{awb}/address", payload, key)

    def payment_mode(self, awb, payload, key):
        return self.request("POST", f"/v1/shipments/{awb}/payment-mode", payload, key)

    def rto(self, awb, payload, key):
        return self.request("POST", f"/v1/shipments/{awb}/rto", payload, key)

    def opt_out(self, awb, key):
        return self.request("POST", f"/v1/shipments/{awb}/opt-out", {}, key)


def _json(response):
    try:
        return response.json()
    except ValueError:
        return None
