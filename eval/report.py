"""Write the evaluation to a file the /eval page renders.

    python eval/report.py
    python eval/report.py --data data/pilot/heldout_gemini.jsonl
    python eval/report.py --extractor live --cache /tmp/live_cache.json \
        --out eval/report-live-pilot.json

Runs the harness once, at the frozen rules baseline, and writes a JSON file.
The page reads eval/report.json and never runs the harness: replaying hundreds
of conversations inside a web request on a 512 MB instance would time out or be
killed. Commit the artifact whenever the numbers change.

The pilot pack writes eval/report.json, which is what the page renders. Any
other file writes eval/report-<name>.json unless --out says otherwise, so
scoring a held-out set can never overwrite the pilot's numbers by accident. The
report records the file it scored under "data", and the page shows it.
"""

import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import run as harness

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.json")


def out_for(data_path=None):
    """The pilot pack's report is the one the page renders; everything else
    gets its own file, named after the data."""
    if os.path.abspath(data_path or harness.PILOT) == os.path.abspath(harness.PILOT):
        return OUT
    stem = os.path.splitext(os.path.basename(data_path))[0]
    return os.path.join(os.path.dirname(OUT), f"report-{stem}.json")


def cached(classify, path):
    """The same classifier, remembering answers it has already been given.

    A live replay is one model call per customer turn, and the same turn appears
    in several conversations. The prompt is identical and the model runs at
    temperature 0, so a second call buys nothing but time and quota. The cache is
    a file of answers keyed by the exact prompt input, so a re-run of the same
    file against the same model is the same report.
    """
    import json as _json

    try:
        with open(path, encoding="utf-8") as handle:
            memory = _json.load(handle)
    except (OSError, ValueError):
        memory = {}

    def wrapped(text, today, language="en", **kwargs):
        key = _json.dumps([text, today.isoformat(), language], ensure_ascii=False)
        if key in memory:
            return memory[key]
        answer = classify(text, today, language=language, **kwargs)
        memory[key] = answer
        with open(path, "w", encoding="utf-8") as handle:
            _json.dump(memory, handle, ensure_ascii=False)
        return answer

    return wrapped


def write(data_path=None, out=None, extractor="rules", cache=None):
    """Score a file and write its report. Returns (result, path written)."""
    data_path = data_path or harness.PILOT
    out = out or out_for(data_path)
    classify = harness.rules_classify if extractor == "rules" else harness.extract.classify
    if cache and extractor == "live":
        classify = cached(classify, cache)

    result = harness.score(classify, path=data_path)
    result["extractor"] = extractor
    if extractor == "live":
        # A live number without the model that produced it is not reproducible,
        # and this one is quoted on the root page.
        import os as _os
        result["model"] = _os.environ.get("LLM_MODEL", "unset")
    result["generated_at"] = dt.datetime.now().astimezone().isoformat(
        timespec="seconds")
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(f"{out}: scored {result['data']} ({result['total']} conversations) "
          f"{result['right']}/{result['total']} = {result['accuracy']:.1%}, "
          f"{len(result['wrong_actions'])} wrong actions, "
          f"{len(result['safe_handoffs'])} safe handoffs, "
          f"{len(result['waiting'])} left waiting")
    return result, out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=None,
                        help="score this jsonl file instead of the pilot pack")
    parser.add_argument("--out", default=None,
                        help="write the report here instead of the default path")
    parser.add_argument("--extractor", default="rules", choices=("rules", "live"))
    parser.add_argument("--cache", default=None,
                        help="reuse model answers for identical prompts (live only)")
    args = parser.parse_args()
    write(args.data, args.out, args.extractor, cache=args.cache)


if __name__ == "__main__":
    main()
