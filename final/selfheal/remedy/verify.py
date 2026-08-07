"""Sandboxed verification: apply the candidate fix on an isolated branch, let
GitHub's runners re-execute CI on it, and treat a green run as proof.

The branch push must use a PAT/App token — pushes made with the default
Actions GITHUB_TOKEN do not trigger workflows, and the triggered run IS the
verification. Re-run-failed-jobs cannot be used here: it replays the old
commit, not the patched one.
"""

from dataclasses import dataclass

from ..config import HEAL_BRANCH_PREFIX, Settings
from ..gh.client import GitHubClient
from ..gh.prs import commit_files, create_branch, delete_branch
from ..gh.runs import RunInfo, wait_for_branch_run
from ..intel.diagnose import ProposedFix


@dataclass
class VerificationResult:
    verified: bool
    detail: str
    branch: str = ""
    fix_sha: str = ""
    evidence_run_url: str = ""
    conclusion: str | None = None


def verify_fix(
    client: GitHubClient,
    settings: Settings,
    run: RunInfo,
    fix: ProposedFix,
    attempt: int,
) -> VerificationResult:
    branch = f"{HEAL_BRANCH_PREFIX}{run.run_id}"
    create_branch(client, run.repo, branch, run.head_sha)
    message = (
        f"ci-heal: {fix.summary}\n\n"
        f"Attempt {attempt} to heal failed run {run.run_id} on {run.head_branch}."
    )
    fix_sha = commit_files(
        client,
        run.repo,
        branch,
        {c.path: c.new_content for c in fix.changes},
        message,
    )
    verification = wait_for_branch_run(
        client, run.repo, branch, fix_sha, settings.verify_timeout_seconds
    )
    if verification is None:
        return VerificationResult(
            False,
            "no verification run appeared or it did not complete in time "
            "(is the push token a PAT? GITHUB_TOKEN pushes do not trigger workflows)",
            branch,
            fix_sha,
        )
    return VerificationResult(
        verified=verification["conclusion"] == "success",
        detail=f"verification run concluded {verification['conclusion']!r}",
        branch=branch,
        fix_sha=fix_sha,
        evidence_run_url=verification["html_url"],
        conclusion=verification["conclusion"],
    )


def cleanup_failed_branch(client: GitHubClient, repo: str, branch: str) -> None:
    delete_branch(client, repo, branch)
