"""Golden-set evaluation for the deterministic engine.

Measures, per case and overall: status accuracy, answer-fact matches, citation
precision and recall, refusal precision and recall, and engine latency. Fails
(non-zero exit) when any metric falls below the thresholds in eval/thresholds.json.

This is a regression benchmark over the synthetic corpus. It is not an estimate
of production accuracy on real customer filings.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

from app.corpus import CorpusStore, View
from app.engine import answer
from app.schema import Role

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = ROOT / "eval" / "golden.jsonl"
THRESHOLDS = ROOT / "eval" / "thresholds.json"


def run(
    cases_path: Path = DEFAULT_CASES, data_dir: Path = ROOT / "data" / "tenants", tenant: str = "northstar"
) -> dict[str, object]:
    corpus = CorpusStore(data_dir).get(tenant)
    views = {role: View.for_role(corpus, role) for role in Role}
    cases = [json.loads(line) for line in cases_path.read_text().splitlines() if line.strip()]
    durations: list[float] = []
    failures: list[dict[str, object]] = []
    status_hits = fact_hits = fact_total = 0
    cited = expected_cited = cited_correct = 0
    tp = fp = fn = 0  # refusal confusion matrix
    for case in cases:
        expect = case["expect"]
        started = perf_counter()
        result = answer(case["question"], views[Role(case.get("role", "analyst"))])
        durations.append((perf_counter() - started) * 1000)
        got_ids = [f.fact_id for f, _ in result.evidence]
        problems = []
        if result.status == expect["status"] and expect.get("reason") in (None, result.reason):
            status_hits += 1
        else:
            problems.append(f"status {result.status}/{result.reason}")
        for needle in expect["contains"]:
            fact_total += 1
            if needle in result.answer:
                fact_hits += 1
            else:
                problems.append(f"missing '{needle}'")
        want = set(expect["citations"])
        cited += len(got_ids)
        expected_cited += len(want)
        cited_correct += len(want & set(got_ids))
        if set(got_ids) != want:
            problems.append(f"citations {sorted(got_ids)}")
        refused_expected, refused_got = expect["status"] == "refused", result.status == "refused"
        tp += refused_expected and refused_got
        fp += refused_got and not refused_expected
        fn += refused_expected and not refused_got
        if problems:
            failures.append({"question": case["question"], "problems": problems})
    p95 = quantiles(durations, n=20)[-1] if len(durations) >= 2 else durations[0]
    return {
        "cases": len(cases),
        "status_accuracy": round(status_hits / len(cases), 4),
        "answer_fact_recall": round(fact_hits / fact_total, 4) if fact_total else 1.0,
        "citation_precision": round(cited_correct / cited, 4) if cited else 1.0,
        "citation_recall": round(cited_correct / expected_cited, 4) if expected_cited else 1.0,
        "refusal_precision": round(tp / (tp + fp), 4) if tp + fp else 1.0,
        "refusal_recall": round(tp / (tp + fn), 4) if tp + fn else 1.0,
        "median_engine_ms": round(median(durations), 3),
        "p95_engine_ms": round(p95, 3),
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, help="write the JSON report here (e.g. for CI artifacts)")
    args = parser.parse_args(argv)
    report = run(args.cases)
    rendered = json.dumps(report, indent=2)
    print(rendered)
    if args.output:
        args.output.write_text(rendered + "\n")
    thresholds = json.loads(THRESHOLDS.read_text())
    breaches = [
        f"{name}={report[name]} (min {minimum})"
        for name, minimum in thresholds["minimum"].items()
        if float(report[name]) < minimum  # type: ignore[arg-type]
    ] + [
        f"{name}={report[name]} (max {maximum})"
        for name, maximum in thresholds["maximum"].items()
        if float(report[name]) > maximum  # type: ignore[arg-type]
    ]
    if breaches:
        print("THRESHOLD BREACH: " + "; ".join(breaches), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
