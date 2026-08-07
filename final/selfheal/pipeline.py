"""The healing pipeline: detect → acquire → distill → contextualize → diagnose
→ (gate, fix, verify) → deliver. `heal_run` drives a live GitHub run; the
diagnose stage is factored out so FailBench and local mode reuse it exactly.
"""

from .audit import AuditTrail
from .config import Settings
from .deliver.deliver import deliver_diagnosis, deliver_fix_pr, deliver_flaky_report
from .gh.client import GitHubClient
from .gh.logs import get_failed_logs
from .gh.prs import get_pr_labels_for_commit, is_protected_branch
from .gh.runs import RunInfo, get_run_info
from .intel import context as ctx_mod
from .intel.diagnose import Diagnosis, build_prompt
from .intel.distill import Distilled, distill
from .intel.llm import LLMProvider, Usage, make_provider
from .intel.memory import FailureMemory
from .remedy.flaky import confirm_deterministic
from .remedy.policy import check_fix_allowed, check_run_healable
from .remedy.verify import cleanup_failed_branch, verify_fix


def diagnose(
    provider: LLMProvider,
    run: RunInfo,
    distilled: Distilled,
    context_sections: str,
) -> tuple[Diagnosis, Usage]:
    prompt = build_prompt(
        run.repo, run.workflow_name, run.head_branch, run.head_sha, distilled.text, context_sections
    )
    result, usage = provider.generate_structured(prompt, Diagnosis)
    return result, usage


def heal_run(settings: Settings, repo: str, run_id: int, allow_fix: bool = True) -> dict:
    audit = AuditTrail(settings.audit_dir, repo, run_id)
    client = GitHubClient(settings.github_token)
    provider = make_provider(settings)
    memory = FailureMemory(settings.memory_db_path, provider)

    # Stage 1-2: run metadata + failing-step logs
    run = get_run_info(client, repo, run_id)
    audit.record("run_loaded", branch=run.head_branch, sha=run.head_sha, steps=len(run.failed_steps))
    gate = check_run_healable(run)
    if not gate.allowed:
        audit.record("refused", reason=gate.reason)
        return {"outcome": "refused", "reason": gate.reason}
    step_logs = get_failed_logs(client, run)

    # Stage 3: distillation
    distilled = distill(step_logs, max_tokens=settings.max_context_tokens // 4)
    audit.record(
        "distilled", original_chars=distilled.original_chars, distilled_chars=distilled.distilled_chars
    )

    # Stage 4: context assembly + memory retrieval
    workflow_path = f".github/workflows/{run.workflow_name}.yml"  # refined below if run payload has path
    raw = client.get_json(f"/repos/{repo}/actions/runs/{run_id}")
    workflow_path = raw.get("path", workflow_path)
    repo_ctx = ctx_mod.assemble_from_github(client, run, distilled.text, workflow_path)
    repo_ctx.similar_failures = memory.similar(repo, distilled.text)
    context_sections = ctx_mod.render_context(repo_ctx)

    # Stage 5: structured diagnosis
    diagnosis, usage = diagnose(provider, run, distilled, context_sections)
    audit.record(
        "diagnosed",
        category=diagnosis.category.value,
        confidence=diagnosis.confidence,
        has_fix=diagnosis.fix is not None,
        tokens_in=usage.input_tokens,
        tokens_out=usage.output_tokens,
    )

    result: dict = {
        "outcome": "diagnosed",
        "category": diagnosis.category.value,
        "root_cause": diagnosis.root_cause,
        "confidence": diagnosis.confidence,
    }

    # Stage 6: remediation gate → flakiness check → verify loop
    fix_note = ""
    if allow_fix:
        labels = get_pr_labels_for_commit(client, repo, run.head_sha)
        protected = is_protected_branch(client, repo, run.head_branch)
        decision = check_fix_allowed(settings, run, diagnosis, labels, protected)
        audit.record("fix_gate", allowed=decision.allowed, reason=decision.reason)
        if decision.allowed:
            verdict = confirm_deterministic(client, settings, run)
            audit.record("flakiness_gate", is_flaky=verdict.is_flaky, detail=verdict.detail)
            if verdict.is_flaky:
                deliver_flaky_report(client, run, verdict.detail)
                memory.store(
                    repo, run_id, "flaky", diagnosis.root_cause, distilled.text, resolved=False
                )
                result["outcome"] = "flaky_refused"
                return result

            current = diagnosis
            for attempt in range(1, settings.max_fix_attempts + 1):
                verification = verify_fix(client, settings, run, current.fix, attempt)
                audit.record(
                    "verification",
                    attempt=attempt,
                    verified=verification.verified,
                    detail=verification.detail,
                    evidence=verification.evidence_run_url,
                )
                if verification.verified:
                    pr_url = deliver_fix_pr(
                        client, run, current, verification.branch, verification.evidence_run_url
                    )
                    audit.record("fix_pr_opened", url=pr_url)
                    memory.store(
                        repo, run_id, current.category.value, current.root_cause,
                        distilled.text, fix_summary=current.fix.summary, resolved=True,
                    )
                    result.update(
                        outcome="fixed",
                        pr_url=pr_url,
                        evidence_run_url=verification.evidence_run_url,
                        attempts=attempt,
                    )
                    return result
                if attempt < settings.max_fix_attempts:
                    # Retry: re-diagnose with the failed attempt as extra evidence.
                    retry_ctx = context_sections + (
                        f"\n## Previous fix attempt (FAILED verification)\n"
                        f"Summary: {current.fix.summary}\n"
                        f"Verification: {verification.detail}\n"
                        "Propose a different fix, or set fix to null if none is safe.\n"
                    )
                    current, retry_usage = diagnose(provider, run, distilled, retry_ctx)
                    audit.record("rediagnosed", has_fix=current.fix is not None)
                    if current.fix is None:
                        break
            cleanup_failed_branch(client, repo, f"ci-heal/run-{run_id}")
            fix_note = (
                "⚠️ An automated fix was attempted but did not pass verification; "
                "no fix PR was opened."
            )
            result["outcome"] = "fix_failed_verification"
        else:
            fix_note = f"ℹ️ Auto-fix not attempted: {decision.reason}."

    # Stage 7: diagnosis delivery (always, unless a fix PR already carries it)
    delivery = deliver_diagnosis(client, run, diagnosis, fix_note)
    audit.record("delivered", **delivery)
    memory.store(
        repo, run_id, diagnosis.category.value, diagnosis.root_cause, distilled.text, resolved=False
    )
    result["delivery"] = delivery
    return result
