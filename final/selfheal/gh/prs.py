"""Branch, commit, and PR automation for the healing loop.

Commits are made via the git data API (blobs → tree → commit → ref) so the
healer never needs a local clone of the target repo. The push happens with the
healer's PAT, which is what makes GitHub trigger a verification run on the
healing branch (default GITHUB_TOKEN pushes are deliberately not triggering).
"""

from github.GithubException import GithubException

from .client import GitHubClient


def create_branch(client: GitHubClient, repo: str, branch: str, from_sha: str) -> None:
    r = client.repo(repo)
    ref = f"refs/heads/{branch}"
    try:
        r.create_git_ref(ref, from_sha)
    except GithubException as e:
        if e.status == 422:  # already exists — reset it to the failing SHA
            r.get_git_ref(f"heads/{branch}").edit(from_sha, force=True)
        else:
            raise


def delete_branch(client: GitHubClient, repo: str, branch: str) -> None:
    try:
        client.repo(repo).get_git_ref(f"heads/{branch}").delete()
    except GithubException:
        pass


def commit_files(
    client: GitHubClient,
    repo: str,
    branch: str,
    files: dict[str, str | None],
    message: str,
) -> str:
    """Commit a set of path -> new content (None = delete) to a branch; returns new SHA."""
    r = client.repo(repo)
    ref = r.get_git_ref(f"heads/{branch}")
    base_commit = r.get_git_commit(ref.object.sha)
    base_tree = base_commit.tree

    from github.InputGitTreeElement import InputGitTreeElement

    elements = []
    for path, content in files.items():
        if content is None:
            elements.append(InputGitTreeElement(path, "100644", "blob", sha=None))
        else:
            blob = r.create_git_blob(content, "utf-8")
            elements.append(InputGitTreeElement(path, "100644", "blob", sha=blob.sha))
    tree = r.create_git_tree(elements, base_tree)
    commit = r.create_git_commit(message, tree, [base_commit])
    ref.edit(commit.sha)
    return commit.sha


def open_pull_request(
    client: GitHubClient,
    repo: str,
    head: str,
    base: str,
    title: str,
    body: str,
) -> str:
    pr = client.repo(repo).create_pull(base=base, head=head, title=title, body=body)
    return pr.html_url


def comment_on_commit_prs(client: GitHubClient, repo: str, sha: str, body: str) -> list[str]:
    """Comment on every open PR containing the commit; falls back to a commit comment."""
    r = client.repo(repo)
    urls = []
    prs = r.get_commit(sha).get_pulls()
    for pr in prs:
        if pr.state == "open":
            urls.append(pr.create_issue_comment(body).html_url)
    if not urls:
        urls.append(r.get_commit(sha).create_comment(body).html_url)
    return urls


def get_pr_labels_for_commit(client: GitHubClient, repo: str, sha: str) -> set[str]:
    labels: set[str] = set()
    try:
        for pr in client.repo(repo).get_commit(sha).get_pulls():
            labels.update(l.name for l in pr.labels)
    except GithubException:
        pass
    return labels


def is_protected_branch(client: GitHubClient, repo: str, branch: str) -> bool:
    r = client.repo(repo)
    if branch == r.default_branch:
        return True
    try:
        return bool(r.get_branch(branch).protected)
    except GithubException:
        return False
