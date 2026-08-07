"""Flakiness gate: re-run the failed jobs once on the same commit before any
fix attempt. If the re-run goes green, the failure was non-deterministic —
emit a flakiness report and refuse to 'fix' it. Published experience (Gradle)
shows a single re-run resolves ~90% of flaky failures, so one gate is decisive.
"""

from dataclasses import dataclass

from ..config import Settings
from ..gh.client import GitHubClient
from ..gh.runs import RunInfo, rerun_failed_jobs, wait_for_run


@dataclass
class FlakinessVerdict:
    is_flaky: bool
    detail: str
    rerun_conclusion: str | None = None


def confirm_deterministic(client: GitHubClient, settings: Settings, run: RunInfo) -> FlakinessVerdict:
    if run.run_attempt > 1:
        # Someone (or we) already re-ran it and it still failed — deterministic enough.
        return FlakinessVerdict(False, f"already on attempt {run.run_attempt} and still failing")
    rerun_failed_jobs(client, run.repo, run.run_id)
    conclusion = wait_for_run(
        client, run.repo, run.run_id, settings.flaky_rerun_timeout_seconds
    )
    if conclusion is None:
        return FlakinessVerdict(False, "re-run timed out; treating as deterministic", None)
    if conclusion == "failure":
        return FlakinessVerdict(False, "failure reproduced on re-run", conclusion)
    return FlakinessVerdict(
        True,
        f"re-run of the same commit concluded {conclusion!r} — failure is non-deterministic",
        conclusion,
    )
