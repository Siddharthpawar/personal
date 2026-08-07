"""Safety policy: every rule that decides whether a fix attempt is allowed.

All checks return a PolicyDecision so refusals are explainable and auditable —
the healer must always be able to say exactly why it did or didn't act.
"""

from dataclasses import dataclass

from ..config import AUTO_FIX_ALLOWLIST, HEAL_BRANCH_PREFIX, KILL_SWITCH_LABEL, FailureCategory, Settings
from ..gh.runs import RunInfo
from ..intel.diagnose import Diagnosis


@dataclass
class PolicyDecision:
    allowed: bool
    reason: str


def check_run_healable(run: RunInfo) -> PolicyDecision:
    """Gate applied before any work: is this a run we should touch at all?"""
    if run.head_branch.startswith(HEAL_BRANCH_PREFIX):
        return PolicyDecision(False, "run is on a ci-heal/* branch (recursion guard)")
    if run.conclusion != "failure":
        return PolicyDecision(False, f"run conclusion is {run.conclusion!r}, not failure")
    return PolicyDecision(True, "run is a healable failure")


def check_fix_allowed(
    settings: Settings,
    run: RunInfo,
    diagnosis: Diagnosis,
    pr_labels: set[str],
    branch_protected: bool,
) -> PolicyDecision:
    """Gate applied after diagnosis: may we attempt an auto-fix?"""
    if KILL_SWITCH_LABEL in pr_labels:
        return PolicyDecision(False, f"kill-switch label {KILL_SWITCH_LABEL!r} present")
    if diagnosis.category not in AUTO_FIX_ALLOWLIST:
        return PolicyDecision(
            False, f"category {diagnosis.category.value!r} is not on the auto-fix allowlist"
        )
    if diagnosis.fix is None or not diagnosis.fix.changes:
        return PolicyDecision(False, "diagnosis includes no concrete fix")
    if diagnosis.confidence < settings.min_fix_confidence:
        return PolicyDecision(
            False,
            f"confidence {diagnosis.confidence:.2f} below threshold {settings.min_fix_confidence}",
        )
    if branch_protected:
        return PolicyDecision(False, f"branch {run.head_branch!r} is protected")
    if diagnosis.category == FailureCategory.FLAKY:
        return PolicyDecision(False, "flaky failures are never auto-fixed")
    for change in diagnosis.fix.changes:
        if change.path.startswith(".github/workflows/") and diagnosis.category not in (
            FailureCategory.CONFIG,
            FailureCategory.ENV_SETUP,
        ):
            return PolicyDecision(
                False, f"fix touches workflow file {change.path!r} outside config/env categories"
            )
    return PolicyDecision(True, "category allowlisted, confident, concrete fix present")
