"""Run-log acquisition: download the logs zip and isolate failing-step logs.

The Actions logs endpoint returns a zip laid out as:
    0_<job name>.txt                  # aggregate log per job
    <job name>/<n>_<step name>.txt   # per-step logs
Every line is prefixed with an ISO-8601 timestamp.
"""

import io
import re
import zipfile
from dataclasses import dataclass

from .client import GitHubClient
from .runs import RunInfo

_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z ?")


@dataclass
class StepLog:
    job_name: str
    step_name: str
    text: str


def download_logs_zip(client: GitHubClient, repo: str, run_id: int) -> bytes:
    return client.rest("GET", f"/repos/{repo}/actions/runs/{run_id}/logs").content


def _strip_timestamps(text: str) -> str:
    return "\n".join(_TIMESTAMP.sub("", line) for line in text.splitlines())


def _norm(name: str) -> str:
    """Zip entries mangle some characters (e.g. '/' -> ''); compare loosely."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def extract_failed_step_logs(zip_bytes: bytes, run: RunInfo) -> list[StepLog]:
    """Pull the log text for each failing step; falls back to the job aggregate."""
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = zf.namelist()
    out: list[StepLog] = []
    for fs in run.failed_steps:
        entry = None
        if fs.step_number >= 0:
            prefix = f"{fs.step_number}_"
            for name in names:
                parts = name.split("/")
                if (
                    len(parts) == 2
                    and _norm(parts[0]) == _norm(fs.job_name)
                    and parts[1].startswith(prefix)
                ):
                    entry = name
                    break
        if entry is None:
            # Job-level failure or unmatched step: use the job aggregate log.
            for name in names:
                if "/" not in name and _norm(name).endswith(_norm(fs.job_name) + "txt"):
                    entry = name
                    break
        if entry is None:
            continue
        text = zf.read(entry).decode("utf-8", errors="replace")
        out.append(StepLog(fs.job_name, fs.step_name, _strip_timestamps(text)))
    return out


def get_failed_logs(client: GitHubClient, run: RunInfo) -> list[StepLog]:
    zip_bytes = download_logs_zip(client, run.repo, run.run_id)
    return extract_failed_step_logs(zip_bytes, run)
