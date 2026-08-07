"""Context assembly: gather what a senior engineer would look at before diagnosing.

Sections are assembled in priority order under a character budget: the
triggering diff, the workflow definition, implicated source files (paths
mentioned in the distilled log), dependency manifests, and similar past
failures from the memory store.
"""

import re
from dataclasses import dataclass, field

# Repo-relative paths that appear in tracebacks/compiler output.
PATH_PATTERN = re.compile(r"(?<![\w/])((?:[\w.-]+/)*[\w.-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|rb|yml|yaml|toml|json|txt|cfg|ini|lock))\b")

IGNORE_PATH_PREFIXES = ("/", "usr/", "opt/", "home/runner/work/_", ".venv/", "site-packages/")


@dataclass
class RepoContext:
    diff: str = ""
    workflow_yaml: str = ""
    workflow_path: str = ""
    manifests: dict[str, str] = field(default_factory=dict)
    source_files: dict[str, str] = field(default_factory=dict)
    similar_failures: list[dict] = field(default_factory=list)


def implicated_paths(distilled_log: str, limit: int = 8) -> list[str]:
    """Candidate repo-relative file paths mentioned in the failure log."""
    seen: list[str] = []
    for m in PATH_PATTERN.finditer(distilled_log):
        p = m.group(1)
        if p.startswith(IGNORE_PATH_PREFIXES) or "site-packages" in p:
            continue
        if p not in seen:
            seen.append(p)
        if len(seen) >= limit:
            break
    return seen


def _section(title: str, body: str, budget: int) -> str:
    if not body:
        return ""
    if len(body) > budget:
        body = body[:budget] + "\n... [truncated]"
    return f"\n## {title}\n{body}\n"


def render_context(ctx: RepoContext, max_chars: int = 24000) -> str:
    """Priority-ordered context sections within a character budget."""
    out = []
    remaining = max_chars

    for title, body in [
        ("Triggering commit diff", ctx.diff),
        (f"Workflow definition ({ctx.workflow_path})", ctx.workflow_yaml),
    ]:
        s = _section(title, body, min(remaining, 8000))
        out.append(s)
        remaining -= len(s)

    for path, content in ctx.source_files.items():
        if remaining <= 500:
            break
        s = _section(f"Current content of `{path}`", content, min(remaining, 4000))
        out.append(s)
        remaining -= len(s)

    for name, content in ctx.manifests.items():
        if remaining <= 500:
            break
        s = _section(f"Manifest `{name}`", content, min(remaining, 2500))
        out.append(s)
        remaining -= len(s)

    if ctx.similar_failures and remaining > 500:
        lines = []
        for f in ctx.similar_failures:
            lines.append(
                f"- [{f['category']}] {f['root_cause']} "
                f"(similarity {f['similarity']:.2f}; fix: {f.get('fix_summary') or 'none'})"
            )
        out.append(_section("Similar past failures in this repo", "\n".join(lines), remaining))

    return "".join(out)


def assemble_from_github(client, run, distilled_text: str, workflow_path: str) -> RepoContext:
    """Gather context via the GitHub API for a live run."""
    from ..gh import content as gh_content

    ctx = RepoContext()
    ctx.diff = gh_content.get_commit_diff(client, run.repo, run.head_sha)
    ctx.workflow_path = workflow_path
    ctx.workflow_yaml = gh_content.get_file(client, run.repo, workflow_path, run.head_sha) or ""
    ctx.manifests = gh_content.get_manifests(client, run.repo, run.head_sha)
    for path in implicated_paths(distilled_text):
        if path in ctx.manifests:
            continue
        body = gh_content.get_file(client, run.repo, path, run.head_sha)
        if body is not None:
            ctx.source_files[path] = body
    return ctx


def assemble_from_local_repo(repo_dir: str, sha: str, distilled_text: str) -> RepoContext:
    """Gather the same context from a local git checkout (offline/dev mode)."""
    import subprocess
    from pathlib import Path

    def git(*args) -> str:
        r = subprocess.run(["git", *args], cwd=repo_dir, capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else ""

    def show(path: str) -> str | None:
        out = subprocess.run(
            ["git", "show", f"{sha}:{path}"], cwd=repo_dir, capture_output=True, text=True
        )
        return out.stdout if out.returncode == 0 else None

    ctx = RepoContext()
    ctx.diff = git("show", "--format=commit %H%n%s%n", sha)[:20000]
    workflows = git("ls-tree", "-r", "--name-only", sha, ".github/workflows").splitlines()
    if workflows:
        ctx.workflow_path = workflows[0]
        ctx.workflow_yaml = show(workflows[0]) or ""
    from ..gh.content import MANIFEST_FILES

    for name in MANIFEST_FILES:
        body = show(name)
        if body is not None:
            ctx.manifests[name] = body
    for path in implicated_paths(distilled_text):
        if path in ctx.manifests:
            continue
        body = show(path)
        if body is not None:
            ctx.source_files[path] = body
    return ctx
