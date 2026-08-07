from selfheal.config import FailureCategory, Settings
from selfheal.gh.runs import RunInfo
from selfheal.intel.diagnose import Diagnosis, FileChange, ProposedFix
from selfheal.remedy.policy import check_fix_allowed, check_run_healable


def make_run(branch="feature/x", conclusion="failure") -> RunInfo:
    return RunInfo(
        run_id=1, repo="o/r", workflow_name="CI", head_branch=branch, head_sha="abc",
        conclusion=conclusion, status="completed", html_url="", run_attempt=1, event="push",
    )


def make_diag(category=FailureCategory.DEPENDENCY, confidence=0.9, with_fix=True) -> Diagnosis:
    fix = ProposedFix(summary="s", changes=[FileChange(path="requirements.txt", new_content="x")])
    return Diagnosis(
        category=category, root_cause="rc", confidence=confidence,
        affected_files=[], explanation="e", fix=fix if with_fix else None,
    )


settings = Settings(min_fix_confidence=0.6)


def test_refuses_heal_branch():
    assert not check_run_healable(make_run(branch="ci-heal/run-5")).allowed


def test_refuses_non_failure():
    assert not check_run_healable(make_run(conclusion="success")).allowed


def test_allows_allowlisted_confident_fix():
    d = check_fix_allowed(settings, make_run(), make_diag(), set(), False)
    assert d.allowed


def test_refuses_logic_category():
    d = check_fix_allowed(settings, make_run(), make_diag(FailureCategory.LOGIC), set(), False)
    assert not d.allowed
    assert "allowlist" in d.reason


def test_refuses_kill_switch():
    d = check_fix_allowed(settings, make_run(), make_diag(), {"ci-heal-off"}, False)
    assert not d.allowed


def test_refuses_low_confidence():
    d = check_fix_allowed(settings, make_run(), make_diag(confidence=0.3), set(), False)
    assert not d.allowed


def test_refuses_protected_branch():
    d = check_fix_allowed(settings, make_run(), make_diag(), set(), True)
    assert not d.allowed


def test_refuses_missing_fix():
    d = check_fix_allowed(settings, make_run(), make_diag(with_fix=False), set(), False)
    assert not d.allowed


def test_refuses_workflow_edit_outside_config():
    diag = make_diag()
    diag.fix.changes[0].path = ".github/workflows/ci.yml"
    d = check_fix_allowed(settings, make_run(), diag, set(), False)
    assert not d.allowed
