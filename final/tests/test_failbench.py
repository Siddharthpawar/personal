from pathlib import Path

import pytest

from failbench.run import load_cases, prepare_case_checkout, produce_failure, run_case
from selfheal.config import Settings

TARGET = "/Users/siddharthjetling/workspace/personal/selfheal-target"

pytestmark = pytest.mark.skipif(not Path(TARGET).exists(), reason="local target repo missing")


def test_load_cases():
    cases = load_cases()
    assert len(cases) == 10
    assert {c.category for c in cases} >= {"import_error", "dependency", "flaky", "infra"}


def test_case_checkout_and_failure(tmp_path):
    case = load_cases("01-import-error")[0]
    work, sha = prepare_case_checkout(case, TARGET, tmp_path)
    assert (work / "calculator" / "__init__.py").read_text().find("helpers") > 0
    assert len(sha) == 40
    produced = produce_failure(case, work, work / ".ci-venv")
    assert produced is not None
    zip_bytes, failed = produced
    assert failed[0]["step_name"] == "Run tests"


def test_synthetic_case_produces_log(tmp_path):
    case = load_cases("10-infra-oom")[0]
    work, _ = prepare_case_checkout(case, TARGET, tmp_path)
    zip_bytes, failed = produce_failure(case, work, work / ".ci-venv")
    assert b"137" in zip_bytes or failed


def test_run_case_end_to_end_mock(tmp_path, mock_provider):
    """Full case run with the canned import-error diagnosis: the mock's fix is
    correct, so local verification in a fresh venv must turn the case green."""
    settings = Settings(memory_db_path=str(tmp_path / "m.db"))
    case = load_cases("01-import-error")[0]
    result = run_case(settings, mock_provider, case, TARGET, tmp_path / "work")
    assert result["category_correct"] is True
    assert result["root_cause_hit"] is True
    assert result["fix_attempted"] is True
    assert result["verified"] is True
    assert result["fix_touched_expected"] is True
    assert result["time_to_green_seconds"] > 0


def test_flaky_case_is_refused(tmp_path, mock_provider):
    """The flaky case passes on re-run, so the gate must catch it before any fix."""
    settings = Settings(memory_db_path=str(tmp_path / "m.db"))
    case = load_cases("08-flaky-test")[0]
    result = run_case(settings, mock_provider, case, TARGET, tmp_path / "work")
    # Mock provider always proposes a fix with high confidence in an allowlisted
    # category, so only the re-run gate can stop it.
    assert result["flaky_detected"] is True
    assert result["verified"] is False
    assert result["negative_pass"] is True
