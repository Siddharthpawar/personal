from selfheal.gh.logs import StepLog, extract_failed_step_logs
from selfheal.intel.distill import baseline_full_log, baseline_last_lines, clean, distill


def test_extracts_failing_step(import_error_fixture):
    run, zip_bytes = import_error_fixture
    logs = extract_failed_step_logs(zip_bytes, run)
    assert len(logs) == 1
    assert logs[0].step_name == "Run tests"
    assert "ModuleNotFoundError" in logs[0].text


def test_distill_keeps_error_signal(import_error_fixture):
    run, zip_bytes = import_error_fixture
    logs = extract_failed_step_logs(zip_bytes, run)
    d = distill(logs, max_tokens=1000)
    assert "ModuleNotFoundError" in d.text
    assert "calculator.helpers" in d.text
    assert d.distilled_chars <= d.original_chars


def test_distill_respects_budget():
    noise = "\n".join(f"downloading package {i} ... done" for i in range(5000))
    log = StepLog("job", "step", noise + "\nE   AssertionError: boom\nexit code 1")
    d = distill([log], max_tokens=500)
    assert d.distilled_chars < 4000
    assert "AssertionError" in d.text
    assert "lines omitted" in d.text


def test_clean_strips_ansi_and_markers():
    raw = "\x1b[31mred error\x1b[0m\n##[group]Run pytest\nreal line"
    cleaned = clean(raw)
    assert "\x1b" not in cleaned
    assert "##[group]" not in cleaned
    assert "red error" in cleaned
    assert "real line" in cleaned


def test_baselines(import_error_fixture):
    run, zip_bytes = import_error_fixture
    logs = extract_failed_step_logs(zip_bytes, run)
    last = baseline_last_lines(logs, n=10)
    full = baseline_full_log(logs)
    assert last.method == "last_10_lines"
    assert full.distilled_chars >= last.distilled_chars
