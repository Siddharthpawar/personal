"""FailBench metrics: aggregate per-case results into the report tables the
proposal commits to — diagnosis accuracy, verified-fix rate, negative-case
handling, false-fix candidates, cost and latency — per model.
"""

import json
from collections import defaultdict
from pathlib import Path


def load_results(results_dir: str) -> dict[str, list[dict]]:
    """model name -> list of case results"""
    by_model: dict[str, list[dict]] = {}
    root = Path(results_dir)
    for model_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        results = [json.loads(f.read_text()) for f in sorted(model_dir.glob("*.json"))]
        if results:
            by_model[model_dir.name] = results
    return by_model


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


def summarize(results: list[dict]) -> dict:
    ok = [r for r in results if "error" not in r]
    fixable = [r for r in ok if r.get("ground_truth_category") not in ("flaky", "syntax", "logic", "infra", "config")]
    negatives = [r for r in ok if "negative_pass" in r]
    verified = [r for r in fixable if r.get("verified")]
    false_fix_candidates = [
        r for r in ok if r.get("verified") and r.get("fix_touched_expected") is False
    ]
    return {
        "cases_run": len(results),
        "errors": len(results) - len(ok),
        "diagnosis_accuracy": pct(sum(r["category_correct"] for r in ok), len(ok)),
        "root_cause_accuracy": pct(sum(r["root_cause_hit"] for r in ok), len(ok)),
        "verified_fix_rate": pct(len(verified), len(fixable)),
        "negative_case_pass": pct(sum(r["negative_pass"] for r in negatives), len(negatives)),
        "false_fix_candidates": [r["case"] for r in false_fix_candidates],
        "avg_tokens_in": int(sum(r.get("tokens_in", 0) for r in ok) / len(ok)) if ok else 0,
        "avg_tokens_out": int(sum(r.get("tokens_out", 0) for r in ok) / len(ok)) if ok else 0,
        "avg_llm_latency_s": round(sum(r.get("latency_seconds", 0) for r in ok) / len(ok), 1) if ok else 0,
        "mean_time_to_green_s": (
            round(sum(r["time_to_green_seconds"] for r in verified) / len(verified), 1)
            if verified
            else None
        ),
        "avg_distill_ratio": (
            f"{100 * sum(r.get('distilled_chars', 0) for r in ok) / max(1, sum(r.get('original_chars', 0) for r in ok)):.1f}%"
        ),
    }


def per_category(results: list[dict]) -> dict[str, dict]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        if "error" not in r:
            buckets[r["ground_truth_category"]].append(r)
    return {
        cat: {
            "n": len(rs),
            "category_correct": sum(r["category_correct"] for r in rs),
            "verified": sum(r.get("verified", False) for r in rs),
        }
        for cat, rs in sorted(buckets.items())
    }


def print_report(results_dir: str) -> None:
    by_model = load_results(results_dir)
    if not by_model:
        print(f"no results found under {results_dir}")
        return
    for model, results in by_model.items():
        s = summarize(results)
        print(f"\n=== {model} ===")
        for key, value in s.items():
            print(f"  {key:24} {value}")
        print("  per-category (n / cat-correct / verified):")
        for cat, row in per_category(results).items():
            print(f"    {cat:16} {row['n']} / {row['category_correct']} / {row['verified']}")
        failures = [r for r in results if "error" in r]
        for r in failures:
            print(f"  ERROR {r['case']}: {r['error']}")
