"""Repository content access: triggering diff, workflow YAML, manifests, source files."""

from .client import GitHubClient

MANIFEST_FILES = [
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "Pipfile",
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
]


def get_file(client: GitHubClient, repo: str, path: str, ref: str) -> str | None:
    try:
        blob = client.repo(repo).get_contents(path, ref=ref)
        return blob.decoded_content.decode("utf-8", errors="replace")
    except Exception:
        return None


def get_commit_diff(client: GitHubClient, repo: str, sha: str, max_chars: int = 20000) -> str:
    """Unified diff of the triggering commit (its patch against first parent)."""
    resp = client.rest(
        "GET",
        f"/repos/{repo}/commits/{sha}",
        headers={"Accept": "application/vnd.github.diff"},
    )
    diff = resp.text
    if len(diff) > max_chars:
        diff = diff[:max_chars] + "\n... [diff truncated]"
    return diff


def get_workflow_yaml(client: GitHubClient, repo: str, run_path: str, ref: str) -> str | None:
    """run_path is the workflow file path from the run payload, e.g. .github/workflows/ci.yml"""
    return get_file(client, repo, run_path, ref)


def get_manifests(client: GitHubClient, repo: str, ref: str) -> dict[str, str]:
    found = {}
    for name in MANIFEST_FILES:
        content = get_file(client, repo, name, ref)
        if content is not None:
            found[name] = content
    return found
