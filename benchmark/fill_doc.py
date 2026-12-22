"""Fill the benchmark section of TECHNICAL.md from a results JSON file.
    python3 benchmark/fill_doc.py [benchmark/results-....json] [--doc TECHNICAL.md]
Only the text between the BENCHMARK markers is replaced, so it can be run again. Without a
file argument it takes the result with the most scenarios, then the newest.
"""

import argparse
import glob
import json
import re
import statistics
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
START = "<!-- BENCHMARK:START -->"
END = "<!-- BENCHMARK:END -->"
NAME = re.compile(
    r"^results-(?P<label>.+)-(?P<playback>real|instant)-(?P<stamp>\d{8}-\d{4})\.json$"
)


def cell(text: Any) -> str:
    return " ".join(str(text).replace("|", "/").split())


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


def table(header: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return out


def derived(run: dict[str, Any]) -> dict[str, float]:
    """The recorded metrics, with the question timing recomputed from the trace."""
    metrics = dict(run["metrics"])
    if run["scenario"] == "question_midway":
        trace = run["trace"]
        ask = next(
            (m for m in trace if m["type"] == "transcript" and "doing right now" in m["text"]),
            None,
        )
        if ask is not None:
            heard = next(
                (m for m in trace if m["_i"] > ask["_i"] and m["type"] in ("speak", "agent_text")),
                None,
            )
            metrics.pop("first_reply_s", None)
            if heard is not None:
                metrics["first_speech_after_question_s"] = heard["_t"] - ask["_t"]
    return metrics


def said_after_last_user(trace: list[dict[str, Any]]) -> tuple[str, str]:
    index = max((i for i, m in enumerate(trace) if m["type"] == "transcript"), default=-1)
    user = trace[index]["text"] if index >= 0 else ""
    text = "".join(m["delta"] for m in trace[index + 1 :] if m["type"] == "agent_text")
    return user, " ".join(text.split())


def build(path: Path) -> str:
    runs: list[dict[str, Any]] = json.loads(path.read_text())
    found = NAME.match(path.name)
    label = found["label"] if found else path.stem
    playback = found["playback"] if found else "unknown"
    if found:
        when = datetime.strptime(found["stamp"], "%Y%m%d-%H%M").strftime("%Y-%m-%d %H:%M")
    else:
        when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    by: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        by.setdefault(run["scenario"], []).append(run)
    per = sorted({len(g) for g in by.values()})
    passed = sum(bool(r["passed"]) for r in runs)
    hard = [c for r in runs for c in r["checks"] if c["hard"]]
    soft = [c for r in runs for c in r["checks"] if not c["hard"]]

    lines = [
        f"Source file: `{path.name}`. Model: `{label}`. Speech playback: {playback}. "
        f"Recorded {when} (local time).",
        "",
        f"{len(runs)} runs over {len(by)} scenarios ({'-'.join(map(str, per))} runs each), "
        f"{passed} recorded as passed. {len(hard) - sum(not c['ok'] for c in hard)} of "
        f"{len(hard)} hard checks held and {len(soft) - sum(not c['ok'] for c in soft)} of "
        f"{len(soft)} soft checks held. Verdicts are shown as scored at the time of the run.",
        "",
    ]

    rows = []
    for name, group in by.items():
        bad_hard = sum(1 for r in group for c in r["checks"] if c["hard"] and not c["ok"])
        flagged = sum(1 for r in group if any(not c["ok"] and not c["hard"] for c in r["checks"]))
        ok = sum(bool(r["passed"]) for r in group)
        rows.append([name, len(group), ok, f"{100 * ok / len(group):.0f}%", bad_hard, flagged])
    lines += table(
        ["Scenario", "Runs", "Passed", "Rate", "Hard checks failed", "Runs with a soft flag"], rows
    )

    lines += [
        "",
        "Latency in seconds, measured from the typed request. With real playback the totals "
        "include the time the agent spends speaking. With three runs, p95 is close to the maximum.",
        "",
    ]
    rows = []
    for name, group in by.items():
        metrics = [derived(r) for r in group]
        for key in sorted({k for m in metrics for k in m}):
            values = [m[key] for m in metrics if key in m]
            rows.append(
                [
                    name,
                    key,
                    len(values),
                    f"{statistics.median(values):.1f}",
                    f"{percentile(values, 0.95):.1f}",
                    f"{max(values):.1f}",
                ]
            )
    lines += table(["Scenario", "Metric", "n", "Median", "p95", "Max"], rows)

    tally: dict[tuple[str, str, bool], list[int]] = {}
    for run in runs:
        for c in run["checks"]:
            entry = tally.setdefault((run["scenario"], c["label"], c["hard"]), [0, 0])
            entry[1] += 1
            entry[0] += 0 if c["ok"] else 1
    failing = [(k, v) for k, v in tally.items() if v[0]]
    if failing:
        lines += ["", "Checks that failed at least once, as recorded:", ""]
        lines += table(
            ["Scenario", "Check", "Kind", "Failed"],
            [[s, label, "hard" if h else "soft", f"{b}/{t}"] for (s, label, h), (b, t) in failing],
        )

    outcomes = Counter(
        (r["scenario"], r["notes"]["outcome"]) for r in runs if "outcome" in r.get("notes", {})
    )
    if outcomes:
        lines += ["", "How the agent handled interruptions and duplicates:", ""]
        lines += [f"- {s}: {o} ({n}x)" for (s, o), n in outcomes.items()]

    lines += ["", "Flagged runs, with what the agent said after the last user message:", ""]
    counter: Counter[str] = Counter()
    flagged_any = False
    for run in runs:
        counter[run["scenario"]] += 1
        bad = [c for c in run["checks"] if not c["ok"]]
        if not bad and not run["error"]:
            continue
        flagged_any = True
        user, said = said_after_last_user(run["trace"])
        lines.append(
            f"- **{run['scenario']}, run {counter[run['scenario']]}** "
            f"({'passed' if run['passed'] else 'failed'}). Last user message: \"{cell(user)[:120]}\"."
        )
        if run["error"]:
            lines.append(f"  - error: {cell(run['error'])[:200]}")
        for c in bad:
            kind = "hard" if c["hard"] else "soft"
            lines.append(f"  - {kind}: {cell(c['label'])}. {cell(c['detail'])[:240]}")
        if said:
            lines.append(f"  - the agent said: \"{said[:300]}\"")
    if not flagged_any:
        lines.append("- none")
    return "\n".join(lines)


def pick() -> Path:
    candidates = []
    for name in glob.glob(str(HERE / "results-*.json")):
        path = Path(name)
        if not NAME.match(path.name):
            continue
        scenarios = len({r["scenario"] for r in json.loads(path.read_text())})
        candidates.append((scenarios, path.name, path))
    if not candidates:
        raise SystemExit("no results-*.json found in benchmark/")
    return max(candidates)[2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", nargs="?")
    parser.add_argument("--doc", default=str(ROOT / "TECHNICAL.md"))
    args = parser.parse_args()
    path = Path(args.file) if args.file else pick()
    print(f"using {path.name}")
    doc = Path(args.doc)
    text = doc.read_text()
    if START not in text or END not in text:
        raise SystemExit(f"{doc} has no benchmark markers")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    doc.write_text(head + START + "\n" + build(path) + "\n" + END + tail)
    print(f"filled {doc}")


if __name__ == "__main__":
    main()
