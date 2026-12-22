"""Print failing checks and the question-midway timeline from a benchmark JSON file.
From backend/:  uv run python ../benchmark/inspect_results.py [file.json]
"""

import glob
import json
import sys
from pathlib import Path


def latest() -> str:
    files = sorted(glob.glob(str(Path(__file__).with_name("results-*.json"))))
    if not files:
        raise SystemExit("no results-*.json found")
    return files[-1]


def describe(m: dict) -> str:
    kind = m["type"]
    if kind == "action":
        return f"{m['tool']} {m['status']} {m.get('summary') or ''}"
    if kind == "state":
        return str(m["value"])
    if kind == "speak":
        return str(m["text"])
    if kind == "agent_text":
        return str(m["delta"])
    if kind == "transcript":
        return "USER: " + str(m["text"])
    return kind


def timeline(run: dict) -> None:
    trace = run["trace"]
    start = next(
        (i for i, m in enumerate(trace) if m["type"] == "transcript" and "doing right now" in m["text"]),
        None,
    )
    if start is None:
        return
    t0 = trace[start]["_t"]
    reply = run["metrics"].get("first_reply_s")
    label = f"{reply:.1f}s" if isinstance(reply, float) else "?"
    print(f"\nquestion_midway timeline, first reply {label}:")
    for m in trace[start : start + 40]:
        print(f"  +{m['_t'] - t0:5.1f}s {m['type']:12} {describe(m)[:110]}")
        if m["type"] == "agent_text":
            break


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else latest()
    runs = json.load(open(path))
    print(path)
    for number, run in enumerate(runs, 1):
        bad = [c for c in run["checks"] if not c["ok"]]
        if run["error"] or bad:
            print(f"\n{run['scenario']} (run {number}) {'PASS' if run['passed'] else 'FAIL'}")
            if run["error"]:
                print("  error:", run["error"])
            for c in bad:
                print(f"  {'hard' if c['hard'] else 'soft'}: {c['label']}: {c['detail']}")
        if run["scenario"] == "question_midway":
            timeline(run)


if __name__ == "__main__":
    main()
