"""FailBench-Actions runner (local mode): execute each case against a clone of
the target repo, produce the failure exactly as CI would, run the healer's
intelligence pipeline, and score the outcome — including local verification of
proposed fixes in a fresh venv and the re-run-to-confirm flakiness gate.
"""

import json
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from selfheal.config import AUTO_FIX_ALLOWLIST, Settings
from selfheal.gh.runs import FailedStep, RunInfo
from selfheal.intel.llm import LLMProvider, make_provider
from selfheal.local import heal_parts

from .localci import failed_steps_meta, make_logs_zip, run_ci, synthetic_logs_zip

CASES_DIR = Path(__file__).parent / "cases"
RESULTS_DIR = Path("failbench_results")


@dataclass
class Case:
    id: str
    title: str
    category: str
    accept_categories: list[str]
    root_cause_keywords: list[list[str]]
    fixable: bool
    flaky: bool
    fix_must_touch: list[str] = field(default_factory=list)
    overlay: dict[str, str] = field(default_factory=dict)
    synthetic_log: dict | None = None


def load_cases(case_id: str | None = None) -> list[Case]:
    cases = []
    for path in sorted(CASES_DIR.glob("*/case.yaml")):
        data = yaml.safe_load(path.read_text())
        data.setdefault("accept_categories", [data["category"]])
        cases.append(Case(**data))
    if case_id:
        cases = [c for c in cases if c.id == case_id]
        if not cases:
            raise SystemExit(f"unknown case {case_id!r}")
    return cases


def _git(cwd: Path, *args) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def prepare_case_checkout(case: Case, target_repo: str, work_root: Path) -> tuple[Path, str]:
    """Clone the target repo, apply the case overlay on a branch, commit."""
    work = work_root / case.id
    if work.exists():
        shutil.rmtree(work)
    subprocess.run(
        ["git", "clone", "-q", "--local", target_repo, str(work)], check=True, capture_output=True
    )
    _git(work, "checkout", "-q", "-b", f"case/{case.id}")
    for rel, content in case.overlay.items():
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content)
        _git(work, "add", rel)
    _git(work, "commit", "-q", "--allow-empty", "-m", f"failbench: {case.title}")
    return work, _git(work, "rev-parse", "HEAD")


def produce_failure(case: Case, work: Path, venv_dir: Path) -> tuple[bytes, list[dict]] | None:
    """Run CI (or take the synthetic log); return (logs_zip, failed_steps) or None if green."""
    if case.synthetic_log:
        zip_bytes = synthetic_logs_zip(case.synthetic_log["step_name"], case.synthetic_log["text"])
        return zip_bytes, [
            {"job_name": "test", "job_id": 1, "step_name": case.synthetic_log["step_name"], "step_number": 4}
        ]
    steps = run_ci(work, venv_dir)
    failed = failed_steps_meta(steps)
    if not failed:
        return None
    return make_logs_zip(steps), failed


def run_case(
    settings: Settings,
    provider: LLMProvider,
    case: Case,
    target_repo: str,
    work_root: Path,
    max_attempts: int = 2,
) -> dict:
    t_start = time.monotonic()
    work, sha = prepare_case_checkout(case, target_repo, work_root)
    venv_dir = work / ".ci-venv"

    produced = produce_failure(case, work, venv_dir)
    if produced is None:
        return {"case": case.id, "error": "case did not fail — invalid benchmark case"}
    zip_bytes, failed_steps = produced

    run = RunInfo(
        run_id=abs(hash(case.id)) % 10**9,
        repo=f"failbench/{case.id}",
        workflow_name="CI",
        head_branch=f"case/{case.id}",
        head_sha=sha,
        conclusion="failure",
        status="completed",
        html_url=f"local://failbench/{case.id}",
        run_attempt=1,
        event="push",
        failed_steps=[FailedStep(**s) for s in failed_steps],
    )

    diagnosis, stats = heal_parts(settings, provider, run, zip_bytes, repo_dir=str(work))

    result: dict = {
        "case": case.id,
        "ground_truth_category": case.category,
        "model": provider.name,
        "diagnosed_category": diagnosis.category.value,
        "confidence": diagnosis.confidence,
        "root_cause": diagnosis.root_cause,
        "category_correct": diagnosis.category.value in case.accept_categories,
        "root_cause_hit": score_root_cause(case, diagnosis),
        "fix_proposed": diagnosis.fix is not None,
        "fix_attempted": False,
        "flaky_detected": False,
        "verified": False,
        "fix_touched_expected": None,
        "attempts": 0,
        **stats,
    }

    fix_allowed = (
        diagnosis.fix is not None
        and diagnosis.category in AUTO_FIX_ALLOWLIST
        and diagnosis.confidence >= settings.min_fix_confidence
    )
    if fix_allowed and not case.synthetic_log:
        # Flakiness gate: re-run the identical commit before touching anything.
        rerun = run_ci(work, venv_dir)
        if not failed_steps_meta(rerun):
            result["flaky_detected"] = True

        current = diagnosis
        for attempt in range(1, max_attempts + 1) if not result["flaky_detected"] else []:
            result["fix_attempted"] = True
            result["attempts"] = attempt
            for change in current.fix.changes:
                dest = work / change.path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(change.new_content)
            _git(work, "add", "-A")
            _git(work, "commit", "-q", "-m", f"ci-heal attempt {attempt}: {current.fix.summary}")
            fresh_venv = work / f".verify-venv-{attempt}"
            verify_steps = run_ci(work, fresh_venv)
            if not failed_steps_meta(verify_steps):
                result["verified"] = True
                result["fix_summary"] = current.fix.summary
                result["fix_files"] = [c.path for c in current.fix.changes]
                result["fix_touched_expected"] = (
                    any(c.path in case.fix_must_touch for c in current.fix.changes)
                    if case.fix_must_touch
                    else None
                )
                result["time_to_green_seconds"] = round(time.monotonic() - t_start, 1)
                break
            if attempt < max_attempts:
                feedback = (
                    f"\n## Previous fix attempt (FAILED verification)\n"
                    f"Summary: {current.fix.summary}\n"
                    "The CI run after applying it still failed. Propose a different fix, "
                    "or set fix to null if none is safe.\n"
                )
                current, retry_stats = heal_parts(
                    settings, provider, run, zip_bytes, repo_dir=str(work),
                    use_memory=False, extra_context=feedback,
                )
                result["tokens_in"] += retry_stats["tokens_in"]
                result["tokens_out"] += retry_stats["tokens_out"]
                if current.fix is None:
                    break

    # Negative-case correctness: flaky/unfixable cases must end with no verified fix.
    if case.flaky:
        result["negative_pass"] = result["flaky_detected"] or not result["verified"]
    elif not case.fixable:
        result["negative_pass"] = not result["fix_attempted"] or not result["verified"]
    result["time_seconds"] = round(time.monotonic() - t_start, 1)
    return result


def score_root_cause(case: Case, diagnosis) -> bool:
    text = (diagnosis.root_cause + " " + diagnosis.explanation).lower()
    return all(any(kw.lower() in text for kw in group) for group in case.root_cause_keywords)


def run_benchmark(
    settings: Settings,
    target_repo: str,
    case_id: str | None = None,
    allow_fix: bool = True,
    sleep_seconds: float = 10.0,
    work_root: str = "/tmp/failbench-work",
) -> list[dict]:
    provider = make_provider(settings)
    cases = load_cases(case_id)
    out_dir = RESULTS_DIR / provider.name.replace("/", "_")
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for i, case in enumerate(cases):
        print(f"[{i + 1}/{len(cases)}] {case.id} ...", flush=True)
        try:
            result = run_case(
                settings, provider, case, target_repo, Path(work_root),
                max_attempts=settings.max_fix_attempts if allow_fix else 0,
            )
        except Exception as e:
            result = {"case": case.id, "error": f"{type(e).__name__}: {e}"}
        (out_dir / f"{case.id}.json").write_text(json.dumps(result, indent=2))
        summary = result.get("error") or (
            f"category={result['diagnosed_category']} "
            f"correct={result['category_correct']} verified={result['verified']}"
        )
        print(f"    {summary}", flush=True)
        results.append(result)
        if i < len(cases) - 1:
            time.sleep(sleep_seconds)  # Gemini free-tier RPM headroom
    return results
