"""Local mode: run the intelligence pipeline offline against fixture logs and a
local git checkout — no GitHub API, no live run. Used for development and by
FailBench's local scoring mode.
"""

import json
from pathlib import Path

from .config import Settings
from .gh.logs import extract_failed_step_logs
from .gh.runs import FailedStep, RunInfo
from .intel import context as ctx_mod
from .intel.diagnose import Diagnosis
from .intel.distill import distill
from .intel.llm import LLMProvider
from .intel.memory import FailureMemory
from .pipeline import diagnose


def load_fixture(meta_path: str) -> tuple[RunInfo, bytes]:
    meta = json.loads(Path(meta_path).read_text())
    steps = [FailedStep(**s) for s in meta.pop("failed_steps")]
    run = RunInfo(**meta, failed_steps=steps)
    logs_path = Path(meta_path).with_name(Path(meta_path).name.replace("_meta.json", "_logs.zip"))
    return run, logs_path.read_bytes()


def heal_parts(
    settings: Settings,
    provider: LLMProvider,
    run: RunInfo,
    zip_bytes: bytes,
    repo_dir: str | None = None,
    use_memory: bool = True,
    extra_context: str = "",
) -> tuple[Diagnosis, dict]:
    """Core offline flow: (run, logs zip, local checkout) → diagnosis + stats."""
    step_logs = extract_failed_step_logs(zip_bytes, run)
    distilled = distill(step_logs, max_tokens=settings.max_context_tokens // 4)

    context_sections = ""
    memory = None
    if repo_dir:
        repo_ctx = ctx_mod.assemble_from_local_repo(repo_dir, run.head_sha, distilled.text)
        if use_memory:
            memory = FailureMemory(settings.memory_db_path, provider)
            repo_ctx.similar_failures = memory.similar(run.repo, distilled.text)
        context_sections = ctx_mod.render_context(repo_ctx)

    diagnosis, usage = diagnose(provider, run, distilled, context_sections + extra_context)

    if memory is not None:
        memory.store(
            run.repo,
            run.run_id,
            diagnosis.category.value,
            diagnosis.root_cause,
            distilled.text,
            fix_summary=diagnosis.fix.summary if diagnosis.fix else None,
        )
    stats = {
        "distill_method": distilled.method,
        "original_chars": distilled.original_chars,
        "distilled_chars": distilled.distilled_chars,
        "tokens_in": usage.input_tokens,
        "tokens_out": usage.output_tokens,
        "latency_seconds": round(usage.latency_seconds, 2),
    }
    return diagnosis, stats


def heal_local(
    settings: Settings,
    provider: LLMProvider,
    meta_path: str,
    repo_dir: str | None = None,
    use_memory: bool = True,
) -> tuple[Diagnosis, dict]:
    run, zip_bytes = load_fixture(meta_path)
    return heal_parts(settings, provider, run, zip_bytes, repo_dir, use_memory)
