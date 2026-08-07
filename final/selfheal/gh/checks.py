"""Checks-API delivery: attach the diagnosis to the failing commit in the Checks UI."""

from .client import GitHubClient


def post_diagnosis_check(
    client: GitHubClient,
    repo: str,
    head_sha: str,
    title: str,
    summary: str,
    text: str,
) -> str | None:
    """Create a completed check run named 'Self-Healing CI' on the failing commit.

    Requires checks:write (App token or PAT on own repos). Returns the check URL,
    or None if the token lacks permission — delivery then relies on PR comments.
    """
    try:
        resp = client.rest(
            "POST",
            f"/repos/{repo}/check-runs",
            json={
                "name": "Self-Healing CI",
                "head_sha": head_sha,
                "status": "completed",
                "conclusion": "neutral",
                "output": {"title": title[:255], "summary": summary[:65000], "text": text[:65000]},
            },
        )
        return resp.json().get("html_url")
    except Exception:
        return None
