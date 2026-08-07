"""Workflow-run inspection and control: jobs, failing steps, re-runs, polling."""

import time
from dataclasses import dataclass, field

from .client import GitHubClient


@dataclass
class FailedStep:
    job_name: str
    job_id: int
    step_name: str
    step_number: int


@dataclass
class RunInfo:
    run_id: int
    repo: str
    workflow_name: str
    head_branch: str
    head_sha: str
    conclusion: str | None
    status: str
    html_url: str
    run_attempt: int
    event: str
    failed_steps: list[FailedStep] = field(default_factory=list)


def get_run_info(client: GitHubClient, repo: str, run_id: int) -> RunInfo:
    run = client.get_json(f"/repos/{repo}/actions/runs/{run_id}")
    info = RunInfo(
        run_id=run_id,
        repo=repo,
        workflow_name=run["name"],
        head_branch=run["head_branch"],
        head_sha=run["head_sha"],
        conclusion=run["conclusion"],
        status=run["status"],
        html_url=run["html_url"],
        run_attempt=run.get("run_attempt", 1),
        event=run["event"],
    )
    jobs = client.get_json(f"/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100")["jobs"]
    for job in jobs:
        if job.get("conclusion") != "failure":
            continue
        steps = [s for s in job.get("steps", []) if s.get("conclusion") == "failure"]
        if not steps:
            # Job failed without a step-level failure record (e.g. runner OOM kill).
            info.failed_steps.append(FailedStep(job["name"], job["id"], "(job-level failure)", -1))
        for s in steps:
            info.failed_steps.append(FailedStep(job["name"], job["id"], s["name"], s["number"]))
    return info


def rerun_failed_jobs(client: GitHubClient, repo: str, run_id: int) -> None:
    client.rest("POST", f"/repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs")


def wait_for_run(
    client: GitHubClient,
    repo: str,
    run_id: int,
    timeout_seconds: int,
    poll_seconds: int = 15,
) -> str | None:
    """Poll until the run completes; returns its conclusion or None on timeout."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        run = client.get_json(f"/repos/{repo}/actions/runs/{run_id}")
        if run["status"] == "completed":
            return run["conclusion"]
        time.sleep(poll_seconds)
    return None


def latest_run_for_branch(
    client: GitHubClient, repo: str, branch: str, head_sha: str | None = None
) -> dict | None:
    """Most recent workflow run triggered on a branch (optionally for an exact SHA)."""
    params = f"branch={branch}&per_page=10"
    if head_sha:
        params += f"&head_sha={head_sha}"
    runs = client.get_json(f"/repos/{repo}/actions/runs?{params}")["workflow_runs"]
    return runs[0] if runs else None


def wait_for_branch_run(
    client: GitHubClient,
    repo: str,
    branch: str,
    head_sha: str,
    timeout_seconds: int,
    poll_seconds: int = 15,
) -> dict | None:
    """Wait for a run to appear for (branch, sha) and complete. Returns the run dict or None."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        run = latest_run_for_branch(client, repo, branch, head_sha)
        if run and run["status"] == "completed":
            return run
        time.sleep(poll_seconds)
    return None
