"""Turn the 2,000 NDR events into the aggregate the /insights page renders.

    python scripts/insights.py

Precomputed rather than parsed on every request: the pack is 933 KB of JSON
lines, and a page that parses it per view is a page that gets slower the more it
is looked at. Commit data/pilot/insights.json whenever the events change; a test
recomputes this from the raw file and fails if the two disagree.
"""

import collections
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVENTS = os.path.join(ROOT, "data", "pilot", "ndr_events.jsonl")
OUT = os.path.join(ROOT, "data", "pilot", "insights.json")


def events():
    with open(EVENTS, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def breakdown(counter, total):
    """Counts and shares, biggest first, ties broken by name so it is stable."""
    return [{"name": name, "count": count, "share": count / total}
            for name, count in sorted(counter.items(),
                                      key=lambda pair: (-pair[1], pair[0]))]


def build():
    reasons = collections.Counter()
    brands = collections.Counter()
    cities = collections.Counter()
    total = 0
    for event in events():
        total += 1
        reasons[event.get("reason_code") or "unknown"] += 1
        brands[event.get("brand") or "unknown"] += 1
        cities[(event.get("address") or {}).get("city") or "unknown"] += 1

    return {
        "source": "data/pilot/ndr_events.jsonl",
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": total,
        "by_reason_code": breakdown(reasons, total),
        "by_brand": breakdown(brands, total),
        "by_city": breakdown(cities, total),
    }


def main():
    result = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(f"{OUT}: {result['total']} events, "
          f"{len(result['by_reason_code'])} reason codes, "
          f"{len(result['by_brand'])} brands, {len(result['by_city'])} cities")


if __name__ == "__main__":
    main()
