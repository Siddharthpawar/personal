"""Delivery: render and post the healer's output where developers already look —
PR comments, commit comments, Checks annotations, and verified fix PRs.
"""

from ..gh.client import GitHubClient
from ..gh.checks import post_diagnosis_check
from ..gh.prs import comment_on_commit_prs, open_pull_request
from ..gh.runs import RunInfo
from ..intel.diagnose import Diagnosis

MARKER = "<!-- self-healing-ci -->"


def render_diagnosis_comment(run: RunInfo, diagnosis: Diagnosis, fix_note: str = "") -> str:
    conf_pct = f"{diagnosis.confidence * 100:.0f}%"
    lines = [
        MARKER,
        "## 🩺 Self-Healing CI — Diagnosis",
        "",
        f"**Run:** [{run.workflow_name} #{run.run_id}]({run.html_url}) on `{run.head_branch}`",
        f"**Category:** `{diagnosis.category.value}` · **Confidence:** {conf_pct}",
        "",
        f"**Root cause:** {diagnosis.root_cause}",
        "",
        diagnosis.explanation,
    ]
    if diagnosis.affected_files:
        lines += ["", "**Affected files:** " + ", ".join(f"`{p}`" for p in diagnosis.affected_files)]
    if fix_note:
        lines += ["", fix_note]
    return "\n".join(lines)


def render_flaky_report(run: RunInfo, detail: str) -> str:
    return "\n".join(
        [
            MARKER,
            "## 🎲 Self-Healing CI — Flaky failure detected",
            "",
            f"**Run:** [{run.workflow_name} #{run.run_id}]({run.html_url}) on `{run.head_branch}`",
            "",
            f"A re-run of the identical commit succeeded: {detail}",
            "",
            "This failure is **non-deterministic**, so no fix was attempted — 'fixing' a flake "
            "would only mask it. Consider quarantining or deflaking the offending test.",
        ]
    )


def render_fix_pr_body(run: RunInfo, diagnosis: Diagnosis, evidence_run_url: str) -> str:
    changes = "\n".join(f"- `{c.path}`" for c in diagnosis.fix.changes) if diagnosis.fix else ""
    return "\n".join(
        [
            MARKER,
            "## ✅ Verified fix from Self-Healing CI",
            "",
            f"**Failed run:** [{run.workflow_name} #{run.run_id}]({run.html_url}) on `{run.head_branch}`",
            f"**Category:** `{diagnosis.category.value}` · **Confidence:** {diagnosis.confidence * 100:.0f}%",
            "",
            f"**Root cause:** {diagnosis.root_cause}",
            "",
            diagnosis.explanation,
            "",
            "### What this PR changes",
            f"**{diagnosis.fix.summary}**" if diagnosis.fix else "",
            changes,
            "",
            "### Evidence",
            f"🟢 This exact change already passed CI: [verification run]({evidence_run_url})",
            "",
            "_This PR was generated automatically. It will never be merged without human review._",
        ]
    )


def deliver_diagnosis(client: GitHubClient, run: RunInfo, diagnosis: Diagnosis, fix_note: str = "") -> dict:
    body = render_diagnosis_comment(run, diagnosis, fix_note)
    comment_urls = comment_on_commit_prs(client, run.repo, run.head_sha, body)
    check_url = post_diagnosis_check(
        client,
        run.repo,
        run.head_sha,
        f"[{diagnosis.category.value}] {diagnosis.root_cause[:200]}",
        body,
        diagnosis.explanation,
    )
    return {"comments": comment_urls, "check": check_url}


def deliver_flaky_report(client: GitHubClient, run: RunInfo, detail: str) -> dict:
    return {"comments": comment_on_commit_prs(client, run.repo, run.head_sha, render_flaky_report(run, detail))}


def deliver_fix_pr(
    client: GitHubClient, run: RunInfo, diagnosis: Diagnosis, branch: str, evidence_run_url: str
) -> str:
    title = f"🩹 ci-heal: {diagnosis.fix.summary}" if diagnosis.fix else "🩹 ci-heal: automated fix"
    return open_pull_request(
        client,
        run.repo,
        head=branch,
        base=run.head_branch,
        title=title,
        body=render_fix_pr_body(run, diagnosis, evidence_run_url),
    )
