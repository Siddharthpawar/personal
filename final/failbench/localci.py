"""Local CI executor: run the target repo's CI steps in a real (throwaway) venv
and package the output exactly like GitHub's run-logs zip. Used both to produce
failure logs for benchmark cases and to VERIFY candidate fixes locally.
"""

import datetime
import io
import subprocess
import venv as venv_mod
import zipfile
from dataclasses import dataclass
from pathlib import Path

JOB_NAME = "test"
# (step_number, name, argv) — {py} is the case venv's python.
CI_STEPS = [
    (4, "Install dependencies", ["{py}", "-m", "pip", "install", "-r", "requirements.txt"]),
    (5, "Run tests", ["{py}", "-m", "pytest", "-v"]),
]


@dataclass
class StepResult:
    number: int
    name: str
    text: str
    conclusion: str


def ensure_venv(venv_dir: Path) -> str:
    py = venv_dir / "bin" / "python"
    if not py.exists():
        venv_mod.EnvBuilder(with_pip=True).create(venv_dir)
    return str(py)


def run_ci(repo_dir: Path, venv_dir: Path, timeout: int = 300) -> list[StepResult]:
    py = ensure_venv(venv_dir)
    results: list[StepResult] = []
    for number, name, argv in CI_STEPS:
        cmd = [a.replace("{py}", py) for a in argv]
        text = f"##[group]Run {' '.join(cmd)}\n##[endgroup]\n"
        try:
            proc = subprocess.run(
                cmd, cwd=repo_dir, capture_output=True, text=True, timeout=timeout
            )
            text += proc.stdout + proc.stderr
            ok = proc.returncode == 0
            if not ok:
                text += f"\n##[error]Process completed with exit code {proc.returncode}.\n"
        except subprocess.TimeoutExpired as e:
            text += (e.stdout or "") + (e.stderr or "")
            text += "\n##[error]The operation was canceled (timeout).\n"
            ok = False
        results.append(StepResult(number, name, text, "success" if ok else "failure"))
        if not ok:
            break  # GitHub skips subsequent steps
    return results


def _timestamp_lines(text: str) -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    out = []
    for i, line in enumerate(text.splitlines()):
        ts = (now + datetime.timedelta(milliseconds=i)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        out.append(f"{ts} {line}")
    return "\n".join(out)


def make_logs_zip(steps: list[StepResult]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        aggregate = []
        for s in steps:
            stamped = _timestamp_lines(s.text)
            zf.writestr(f"{JOB_NAME}/{s.number}_{s.name}.txt", stamped)
            aggregate.append(stamped)
        zf.writestr(f"0_{JOB_NAME}.txt", "\n".join(aggregate))
    return buf.getvalue()


def synthetic_logs_zip(step_name: str, text: str, step_number: int = 4) -> bytes:
    """Package a hand-written log (e.g. GitHub-side workflow parse errors, OOM)."""
    return make_logs_zip([StepResult(step_number, step_name, text, "failure")])


def failed_steps_meta(steps: list[StepResult]) -> list[dict]:
    return [
        {"job_name": JOB_NAME, "job_id": 1, "step_name": s.name, "step_number": s.number}
        for s in steps
        if s.conclusion == "failure"
    ]
