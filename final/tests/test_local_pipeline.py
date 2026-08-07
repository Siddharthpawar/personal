from pathlib import Path

from selfheal.config import Settings
from selfheal.intel.memory import FailureMemory
from selfheal.local import heal_local

FIXTURES = Path(__file__).parent / "fixtures"
TARGET = "/Users/siddharthjetling/workspace/personal/selfheal-target"


def test_heal_local_end_to_end(tmp_path, mock_provider):
    settings = Settings(memory_db_path=str(tmp_path / "mem.db"))
    diagnosis, stats = heal_local(
        settings, mock_provider, str(FIXTURES / "import_error_meta.json"),
        repo_dir=TARGET if Path(TARGET).exists() else None,
    )
    assert diagnosis.category.value == "import_error"
    assert stats["distilled_chars"] > 0
    # The prompt must contain the distilled error, and context if repo present.
    prompt = mock_provider.prompts[0]
    assert "ModuleNotFoundError" in prompt
    if Path(TARGET).exists():
        assert "calculator/__init__.py" in prompt


def test_memory_store_and_retrieve(tmp_path, mock_provider):
    mem = FailureMemory(str(tmp_path / "m.db"), mock_provider)
    mem.store("o/r", 1, "import_error", "missing helpers module", "ModuleNotFoundError: helpers")
    hits = mem.similar("o/r", "ModuleNotFoundError: helpers again")
    assert hits and hits[0]["category"] == "import_error"
    assert mem.similar("other/repo", "anything") == []


def test_webhook_filters_events():
    from selfheal.app.webhook import create_app

    app = create_app(Settings())
    client = app.test_client()
    assert client.get("/healthz").status_code == 200
    r = client.post("/webhook", json={}, headers={"X-GitHub-Event": "push"})
    assert r.status_code == 200 and r.get_json()["ignored"] == "push"
    r = client.post(
        "/webhook",
        json={"action": "completed", "workflow_run": {"conclusion": "success", "id": 1},
              "repository": {"full_name": "o/r"}},
        headers={"X-GitHub-Event": "workflow_run"},
    )
    assert "ignored" in r.get_json()


def test_webhook_signature_rejected():
    from selfheal.app.webhook import create_app

    app = create_app(Settings(github_webhook_secret="topsecret"))
    client = app.test_client()
    r = client.post("/webhook", json={}, headers={"X-GitHub-Event": "workflow_run"})
    assert r.status_code == 401
