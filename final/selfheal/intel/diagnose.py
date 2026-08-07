"""Structured diagnosis: one LLM call returning category, root cause, confidence,
affected files — and, for allowlisted categories, a concrete candidate fix.

Fixes are expressed as full-file replacements rather than unified diffs: the
allowlisted categories touch small files (manifests, YAML, imports, assertions)
and models produce valid whole files far more reliably than valid hunks.
"""

from pydantic import BaseModel, Field

from ..config import FailureCategory


class FileChange(BaseModel):
    path: str = Field(description="Repository-relative path of the file to write")
    new_content: str = Field(description="Complete new content of the file")


class ProposedFix(BaseModel):
    summary: str = Field(description="One-line description of the fix")
    changes: list[FileChange]


class Diagnosis(BaseModel):
    category: FailureCategory
    root_cause: str = Field(description="Precise root cause in 1-3 sentences")
    confidence: float = Field(ge=0, le=1)
    affected_files: list[str] = Field(description="Repo-relative paths implicated in the failure")
    explanation: str = Field(
        description="Markdown explanation for the developer: what failed, why, evidence from the log"
    )
    fix: ProposedFix | None = Field(
        default=None,
        description="Concrete fix ONLY for mechanically verifiable categories; null otherwise",
    )


PROMPT_TEMPLATE = """You are a senior CI engineer diagnosing a failed GitHub Actions run.

Repository: {repo}
Workflow: {workflow_name} | Branch: {branch} | Commit: {sha}

## Distilled failure log
{distilled_log}
{context_sections}
## Your task
1. Categorize the failure as one of: dependency, config, import_error, env_setup,
   test_assertion, syntax, logic, infra, flaky, unknown.
2. State the precise root cause (grounded in the log evidence — quote the decisive line).
3. List the affected files (repo-relative paths).
4. Write a short markdown explanation a developer can act on.
5. ONLY if the category is one of [dependency, config, import_error, env_setup,
   test_assertion] AND you are confident the fix is mechanical and safe, propose a fix
   as complete replacement content for each changed file. The current content of the
   relevant files is provided above where available — base changes on it exactly.
   Never propose fixes that change business logic. If unsure, set fix to null.

Be honest about confidence: 0.9+ only when the log names the exact cause.
"""


def build_prompt(
    repo: str,
    workflow_name: str,
    branch: str,
    sha: str,
    distilled_log: str,
    context_sections: str = "",
) -> str:
    return PROMPT_TEMPLATE.format(
        repo=repo,
        workflow_name=workflow_name,
        branch=branch,
        sha=sha,
        distilled_log=distilled_log,
        context_sections=context_sections or "\n",
    )
