"""Central configuration: environment, safety allowlist, and guardrail limits."""

from enum import Enum

from pydantic_settings import BaseSettings, SettingsConfigDict


class FailureCategory(str, Enum):
    DEPENDENCY = "dependency"          # bad pins, resolver conflicts, lockfile drift
    CONFIG = "config"                  # workflow YAML / tool config errors
    IMPORT_ERROR = "import_error"      # missing/renamed modules
    ENV_SETUP = "env_setup"            # missing env vars, wrong runtime version
    TEST_ASSERTION = "test_assertion"  # stale expected values in tests
    SYNTAX = "syntax"                  # compile/syntax errors
    LOGIC = "logic"                    # business-logic bugs — never auto-fixed
    INFRA = "infra"                    # OOM, timeout, runner/network issues
    FLAKY = "flaky"                    # non-deterministic — never auto-fixed
    UNKNOWN = "unknown"


# Categories the remediation agent is allowed to attempt a fix for.
# Everything else is diagnosis-only by design (see proposal §2).
AUTO_FIX_ALLOWLIST = frozenset(
    {
        FailureCategory.DEPENDENCY,
        FailureCategory.CONFIG,
        FailureCategory.IMPORT_ERROR,
        FailureCategory.ENV_SETUP,
        FailureCategory.TEST_ASSERTION,
    }
)

HEAL_BRANCH_PREFIX = "ci-heal/run-"
KILL_SWITCH_LABEL = "ci-heal-off"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Auth. github_token must be a PAT (or App installation token): pushes made
    # with the default Actions GITHUB_TOKEN do not trigger workflow runs, and a
    # triggered run on the healing branch is the verification mechanism.
    github_token: str = ""
    gemini_api_key: str = ""

    # GitHub App mode (webhook server)
    github_webhook_secret: str = ""
    github_app_id: str = ""
    github_app_private_key_path: str = ""

    # Models (Gemini free tier)
    model: str = "gemini-2.5-flash"
    embedding_model: str = "gemini-embedding-001"

    # Guardrails
    max_fix_attempts: int = 2
    verify_timeout_seconds: int = 900
    flaky_rerun_timeout_seconds: int = 600
    max_context_tokens: int = 16000
    min_fix_confidence: float = 0.6

    # Storage
    memory_db_path: str = "selfheal_memory.db"
    audit_dir: str = "selfheal_audit"


def load_settings() -> Settings:
    s = Settings()
    if not s.github_token:
        import os
        # Fall back to ambient tokens: Actions injects GITHUB_TOKEN; gh CLI users have GH_TOKEN.
        s.github_token = os.environ.get("HEALER_GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    return s
