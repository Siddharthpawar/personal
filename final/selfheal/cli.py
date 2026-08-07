"""Command-line entry points: heal a run, serve webhooks, run the benchmark."""

import json
import sys

import click

from .config import load_settings


@click.group()
def main():
    """Self-Healing CI — diagnose and repair failed GitHub Actions runs."""


@main.command()
@click.option("--repo", required=True, help="owner/name of the repository")
@click.option("--run-id", required=True, type=int, help="ID of the failed workflow run")
@click.option("--no-fix", is_flag=True, help="Diagnosis only; skip remediation")
@click.option("--model", default=None, help="Override the LLM model")
def heal(repo: str, run_id: int, no_fix: bool, model: str | None):
    """Diagnose (and, if allowlisted, fix and verify) a failed workflow run."""
    settings = load_settings()
    if model:
        settings.model = model
    from .pipeline import heal_run

    result = heal_run(settings, repo, run_id, allow_fix=not no_fix)
    click.echo(json.dumps(result, indent=2, default=str))
    sys.exit(0)


@main.command("heal-local")
@click.option("--meta", "meta_path", required=True, help="Path to a <name>_meta.json fixture")
@click.option("--repo-dir", default=None, help="Local git checkout of the target repo (for context)")
@click.option("--model", default=None)
def heal_local_cmd(meta_path: str, repo_dir: str | None, model: str | None):
    """Diagnose a recorded failure offline (fixture logs + local repo context)."""
    settings = load_settings()
    if model:
        settings.model = model
    from .intel.llm import make_provider
    from .local import heal_local

    diagnosis, stats = heal_local(settings, make_provider(settings), meta_path, repo_dir)
    from .deliver.deliver import render_diagnosis_comment
    from .gh.runs import RunInfo
    from .local import load_fixture

    run, _ = load_fixture(meta_path)
    click.echo(render_diagnosis_comment(run, diagnosis))
    click.echo("\n--- stats ---")
    click.echo(json.dumps(stats, indent=2))
    if diagnosis.fix:
        click.echo("\n--- proposed fix ---")
        click.echo(diagnosis.fix.summary)
        for c in diagnosis.fix.changes:
            click.echo(f"\n### {c.path}\n{c.new_content}")


@main.command()
@click.option("--port", default=8000, type=int)
def serve(port: int):
    """Run the GitHub App webhook server (local, pair with a smee.io tunnel)."""
    settings = load_settings()
    from .app.webhook import create_app

    create_app(settings).run(host="127.0.0.1", port=port)


@main.group()
def bench():
    """FailBench-Actions: seed cases and run the evaluation."""


@bench.command("run")
@click.option("--repo-dir", required=True, help="Path to a local clone of the target repo")
@click.option("--case", "case_id", default=None, help="Run one case (default: all)")
@click.option("--model", default=None)
@click.option("--no-fix", is_flag=True, help="Score diagnosis only")
@click.option("--sleep", "sleep_seconds", default=10.0, help="Pause between cases (free-tier RPM)")
def bench_run(repo_dir: str, case_id: str | None, model: str | None, no_fix: bool, sleep_seconds: float):
    settings = load_settings()
    if model:
        settings.model = model
    from failbench.run import run_benchmark

    run_benchmark(settings, repo_dir, case_id, allow_fix=not no_fix, sleep_seconds=sleep_seconds)


@bench.command("report")
@click.option("--results-dir", default="failbench_results")
def bench_report(results_dir: str):
    from failbench.metrics import print_report

    print_report(results_dir)
