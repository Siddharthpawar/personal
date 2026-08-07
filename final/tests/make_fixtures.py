"""Generate Actions-style log fixtures by running the target repo's CI locally.

GitHub's run-logs zip looks like:
    0_<job>.txt            aggregate per job
    <job>/<n>_<step>.txt   per-step logs, every line prefixed with an ISO timestamp

We reproduce that layout from real local command output so distillation and
diagnosis can be developed offline against authentic error text.

Usage:
    python tests/make_fixtures.py <target-repo-path> <branch> <fixture-name>
"""

import datetime
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"

# Mirrors .github/workflows/ci.yml in the target repo: (step_number, name, command).
# Steps 1-3 (checkout, setup-python) are platform noise; the meaningful ones follow.
# {py} is replaced with the target repo's own venv python (avoids PEP 668 noise).
CI_STEPS = [
    (4, "Install dependencies", ["{py}", "-m", "pip", "install", "--quiet", "--dry-run", "-r", "requirements.txt"]),
    (5, "Run tests", ["{py}", "-m", "pytest", "-v"]),
]
JOB_NAME = "test"


def timestamp_lines(text: str) -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    out = []
    for i, line in enumerate(text.splitlines()):
        ts = (now + datetime.timedelta(milliseconds=i)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        out.append(f"{ts} {line}")
    return "\n".join(out)


def main(repo_path: str, branch: str, name: str) -> None:
    repo = Path(repo_path)
    subprocess.run(["git", "checkout", "-q", branch], cwd=repo, check=True)
    head_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()

    py = str(repo / ".venv" / "bin" / "python")
    step_logs: dict[int, tuple[str, str, str]] = {}  # number -> (name, text, conclusion)
    failed = False
    for number, step_name, cmd in CI_STEPS:
        if failed:
            break  # GitHub skips later steps after a failure
        cmd = [c.replace("{py}", py) for c in cmd]
        proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True)
        text = f"##[group]Run {' '.join(cmd)}\n##[endgroup]\n" + proc.stdout + proc.stderr
        conclusion = "success" if proc.returncode == 0 else "failure"
        if conclusion == "failure":
            text += f"\n##[error]Process completed with exit code {proc.returncode}.\n"
            failed = True
        step_logs[number] = (step_name, text, conclusion)

    FIXTURES.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        aggregate = []
        for number, (step_name, text, _) in sorted(step_logs.items()):
            stamped = timestamp_lines(text)
            zf.writestr(f"{JOB_NAME}/{number}_{step_name}.txt", stamped)
            aggregate.append(stamped)
        zf.writestr(f"0_{JOB_NAME}.txt", "\n".join(aggregate))
    (FIXTURES / f"{name}_logs.zip").write_bytes(buf.getvalue())

    meta = {
        "run_id": 999000001,
        "repo": "local/selfheal-target",
        "workflow_name": "CI",
        "head_branch": branch,
        "head_sha": head_sha,
        "conclusion": "failure" if failed else "success",
        "status": "completed",
        "html_url": f"local://selfheal-target/runs/{name}",
        "run_attempt": 1,
        "event": "push",
        "failed_steps": [
            {"job_name": JOB_NAME, "job_id": 1, "step_name": s_name, "step_number": num}
            for num, (s_name, _, concl) in sorted(step_logs.items())
            if concl == "failure"
        ],
    }
    (FIXTURES / f"{name}_meta.json").write_text(json.dumps(meta, indent=2))
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    print(f"wrote {name}_logs.zip + {name}_meta.json (failed={failed})")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
