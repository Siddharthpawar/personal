"""Log distillation: reduce raw CI logs to the true error signal.

The real error is often hundreds of lines before the final exit-code line
(e.g. the first compiler error, the pytest traceback before the summary).
We score every line against a bank of error-signal patterns, find the densest
error regions, and emit windows around them within a token budget.

Baselines (`last_lines`, `full_log`) are kept here too — FailBench measures
distillation against them on diagnosis accuracy and token cost.
"""

import re
from dataclasses import dataclass

from ..gh.logs import StepLog

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b\][^\x07]*\x07")
GHA_MARKER = re.compile(r"^##\[(group|endgroup|command)\]")

# (pattern, weight) — higher weight = stronger evidence of the true error.
ERROR_PATTERNS: list[tuple[re.Pattern, int]] = [
    (re.compile(r"##\[error\]"), 5),
    (re.compile(r"\bTraceback \(most recent call last\)", re.I), 8),
    (re.compile(r"^\s*E\s{3}\w"), 6),                      # pytest error line
    (re.compile(r"\b(Error|Exception)\b:"), 6),
    (re.compile(r"\b(FAILED|FAILURE|FATAL)\b"), 5),
    (re.compile(r"\bModuleNotFoundError|ImportError\b"), 8),
    (re.compile(r"\bSyntaxError|IndentationError\b"), 8),
    (re.compile(r"\bAssertionError\b"), 7),
    (re.compile(r"\bnpm ERR!|ERESOLVE\b"), 6),
    (re.compile(r"\berror\[E\d+\]"), 7),                   # rustc
    (re.compile(r"\bundefined reference\b|\bld returned\b"), 6),
    (re.compile(r"No matching distribution|Could not find a version|ResolutionImpossible", re.I), 8),
    (re.compile(r"Killed|OOMKilled|out of memory", re.I), 7),
    (re.compile(r"The operation was canceled|timed out", re.I), 5),
    (re.compile(r"Invalid workflow file|error parsing called workflow", re.I), 8),
    (re.compile(r"KeyError|ValueError|TypeError|AttributeError|NameError"), 5),
    (re.compile(r"\berror\b", re.I), 2),
    (re.compile(r"\bwarning\b", re.I), 1),
    (re.compile(r"exit code [1-9]"), 4),
    (re.compile(r"short test summary info"), 4),
]

CONTEXT_BEFORE = 6
CONTEXT_AFTER = 4


@dataclass
class Distilled:
    text: str
    method: str
    original_chars: int
    distilled_chars: int


def clean(text: str) -> str:
    text = ANSI.sub("", text)
    return "\n".join(l for l in text.splitlines() if not GHA_MARKER.match(l))


def score_lines(lines: list[str]) -> list[int]:
    scores = [0] * len(lines)
    for i, line in enumerate(lines):
        for pattern, weight in ERROR_PATTERNS:
            if pattern.search(line):
                scores[i] += weight
    return scores


def _select_windows(lines: list[str], scores: list[int], budget_chars: int) -> str:
    """Greedily take context windows around the highest-scoring lines until budget."""
    ranked = sorted(
        (i for i, s in enumerate(scores) if s > 0), key=lambda i: scores[i], reverse=True
    )
    keep: set[int] = set()
    spent = 0
    # Always keep the tail — exit-code and summary lines anchor the failure.
    for i in range(max(0, len(lines) - 15), len(lines)):
        if i not in keep:
            keep.add(i)
            spent += len(lines[i]) + 1
    for idx in ranked:
        window = range(max(0, idx - CONTEXT_BEFORE), min(len(lines), idx + CONTEXT_AFTER + 1))
        new = [i for i in window if i not in keep]
        cost = sum(len(lines[i]) + 1 for i in new)
        if spent + cost > budget_chars:
            continue
        keep.update(new)
        spent += cost
        if spent >= budget_chars:
            break

    out: list[str] = []
    prev = -1
    for i in sorted(keep):
        if i > prev + 1:
            out.append(f"    ... [{i - prev - 1} lines omitted] ...")
        out.append(lines[i])
        prev = i
    return "\n".join(out)


def distill(step_logs: list[StepLog], max_tokens: int = 4000) -> Distilled:
    """Primary method: error-locality windows across all failing steps."""
    budget_chars = max_tokens * 4  # ~4 chars/token heuristic
    parts = []
    original = 0
    for sl in step_logs:
        cleaned = clean(sl.text)
        original += len(sl.text)
        lines = cleaned.splitlines()
        scores = score_lines(lines)
        per_step_budget = budget_chars // max(1, len(step_logs))
        body = (
            _select_windows(lines, scores, per_step_budget)
            if len(cleaned) > per_step_budget
            else cleaned
        )
        parts.append(f"### Failing step: {sl.job_name} / {sl.step_name}\n{body}")
    text = "\n\n".join(parts)
    return Distilled(text, "error_locality", original, len(text))


def baseline_last_lines(step_logs: list[StepLog], n: int = 100) -> Distilled:
    parts = []
    original = 0
    for sl in step_logs:
        cleaned = clean(sl.text)
        original += len(sl.text)
        tail = "\n".join(cleaned.splitlines()[-n:])
        parts.append(f"### Failing step: {sl.job_name} / {sl.step_name}\n{tail}")
    text = "\n\n".join(parts)
    return Distilled(text, f"last_{n}_lines", original, len(text))


def baseline_full_log(step_logs: list[StepLog], cap_chars: int = 300_000) -> Distilled:
    parts = []
    original = 0
    for sl in step_logs:
        cleaned = clean(sl.text)
        original += len(sl.text)
        parts.append(f"### Failing step: {sl.job_name} / {sl.step_name}\n{cleaned}")
    text = "\n\n".join(parts)[:cap_chars]
    return Distilled(text, "full_log", original, len(text))
