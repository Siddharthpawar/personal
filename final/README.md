# Self-Healing CI

An agentic failure diagnosis & auto-remediation system for GitHub Actions.
**CMPE 298i — Major Project, San José State University.**

When a GitHub Actions build fails, the healer diagnoses the root cause using
repository context, attempts a fix for safety-allowlisted categories in a
sandboxed re-run, and — only if the fix verifiably turns the build green —
opens a pull request containing the diagnosis, the code change, and the
passing-run evidence. Failures it cannot or should not fix get a precise,
evidence-linked explanation on the PR instead.

## The seven stages

```
failure ─▶ log acquisition ─▶ distillation ─▶ context assembly ─▶ diagnosis
                                                                      │
        delivery ◀─ sandboxed verification ◀─ policy + flakiness gate ┘
```

1. **Detect** — a `workflow_run` watcher ([templates/ci-heal.yml](templates/ci-heal.yml))
   or the GitHub App webhook server ([selfheal/app/webhook.py](selfheal/app/webhook.py))
   fires on `conclusion: failure`.
2. **Acquire** — per-job/per-step logs via the Actions REST API
   ([selfheal/gh/logs.py](selfheal/gh/logs.py)), isolated to the failing steps.
3. **Distill** — ANSI stripping + weighted error-locality scoring reduce the log
   to the true error signal within a token budget
   ([selfheal/intel/distill.py](selfheal/intel/distill.py)); `last-100-lines` and
   `full-log` baselines are kept for evaluation.
4. **Contextualize** — the triggering diff, workflow YAML, dependency manifests,
   implicated source files, and similar past failures from the embedding-backed
   failure memory ([selfheal/intel/memory.py](selfheal/intel/memory.py)).
5. **Diagnose** — one structured LLM call returns category, root cause,
   confidence, affected files, and (for allowlisted categories) a concrete fix
   ([selfheal/intel/diagnose.py](selfheal/intel/diagnose.py)).
6. **Gate, fix, verify** — the safety policy
   ([selfheal/remedy/policy.py](selfheal/remedy/policy.py)) allows fixes only for
   `dependency`, `config`, `import_error`, `env_setup`, `test_assertion`; a
   re-run-to-confirm gate refuses flaky failures; the fix is committed to an
   isolated `ci-heal/run-<id>` branch and GitHub's own runners re-execute CI —
   green is the proof ([selfheal/remedy/verify.py](selfheal/remedy/verify.py)).
7. **Deliver** — a verified fix PR with evidence link, or a diagnosis comment +
   Checks-API annotation ([selfheal/deliver/deliver.py](selfheal/deliver/deliver.py)).

## Safety by design

- **Category allowlist** — business logic is never auto-fixed.
- **Flakiness gate** — one re-run of the identical commit before any fix
  attempt; flaky failures get a flakiness report, never a fake fix.
- **Bounded retries** — at most 2 fix attempts, then stand down.
- **Protected branches excluded**; `ci-heal-off` label is a kill switch.
- **PRs are proposed, never merged** — a human reviews every fix.
- **Full audit trail** — every decision is logged as JSON per incident.
- **Recursion guards** — `ci-heal/*` runs are never healed.

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
export GEMINI_API_KEY=...        # free key: aistudio.google.com
export HEALER_GITHUB_TOKEN=...   # fine-grained PAT; NOT the Actions GITHUB_TOKEN
```

> The PAT matters: pushes made with the default `GITHUB_TOKEN` do not trigger
> workflows, and the triggered run on the healing branch **is** the verification.

## Usage

```bash
# Heal a live failed run
selfheal heal --repo owner/name --run-id 1234567890

# Diagnose a recorded failure offline (no GitHub needed)
selfheal heal-local --meta tests/fixtures/import_error_meta.json \
                    --repo-dir ../selfheal-target

# GitHub App front door (pair with: npx smee-client --url https://smee.io/<ch> --target http://127.0.0.1:8000/webhook)
selfheal serve --port 8000

# FailBench-Actions: run the benchmark locally, then report
selfheal bench run --repo-dir ../selfheal-target
selfheal bench run --repo-dir ../selfheal-target --model gemini-2.5-pro
selfheal bench report
```

To enable healing on a repository, copy [templates/ci-heal.yml](templates/ci-heal.yml)
into `.github/workflows/` on the default branch and set the two secrets.

## FailBench-Actions

A reproducible benchmark of failure cases with ground-truth causes and fixes
([failbench/cases/](failbench/cases/)): import errors, syntax errors, stale test
assertions, nonexistent dependency pins, resolver conflicts, missing packages,
missing environment variables, broken workflow YAML, OOM kills, and a
deliberately flaky test the system must refuse to fix. The local runner
executes each case's CI in a real throwaway venv, applies the healer's fix, and
re-verifies in a **fresh** venv — measuring:

| Metric | Meaning |
|---|---|
| Verified-fix rate | failures resolved end-to-end with a green verification run |
| Diagnosis accuracy | root-cause category matches ground truth |
| Negative-case pass | flaky/unfixable cases correctly refused |
| False-fix candidates | fixes that passed verification but touched unexpected files |
| Cost & latency | tokens per incident, distillation ratio, time-to-green |

## Repository layout

```
selfheal/            the healer package (gh / intel / remedy / deliver / app)
failbench/           benchmark cases, local CI executor, runner, metrics
templates/ci-heal.yml  the watcher workflow for target repos
tests/               pytest suite + recorded log fixtures
```

## Team

| Member | Ownership |
|---|---|
| Siddharth Jetling | GitHub integration layer |
| Mohit Reddy Amanaganti | Intelligence layer |
| Yaswanth Venkata Satya Naga Sai Dokala | FailBench & evaluation |
