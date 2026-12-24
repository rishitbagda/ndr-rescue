"""Write the evaluation to a file the /eval page renders.

    python eval/report.py

Runs the harness once, at the frozen rules baseline, and writes eval/report.json.
The page reads that file and never runs the harness: replaying 300 conversations
inside a web request on a 512 MB instance would time out or be killed. Commit the
artifact whenever the numbers change.
"""

import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import run as harness

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.json")


def main():
    result = harness.score(harness.rules_classify)
    result["extractor"] = "rules"
    result["generated_at"] = dt.datetime.now().astimezone().isoformat(
        timespec="seconds")
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(f"{OUT}: {result['right']}/{result['total']} = "
          f"{result['accuracy']:.1%}, {len(result['wrong_actions'])} wrong "
          f"actions, {len(result['safe_handoffs'])} safe handoffs, "
          f"{len(result['waiting'])} left waiting")


if __name__ == "__main__":
    main()
