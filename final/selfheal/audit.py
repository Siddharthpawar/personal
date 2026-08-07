"""Per-incident JSON audit trail: every decision the healer makes, on disk."""

import json
import time
from pathlib import Path


class AuditTrail:
    def __init__(self, audit_dir: str, repo: str, run_id: int):
        self.path = Path(audit_dir) / f"{repo.replace('/', '__')}-run{run_id}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, event: str, **data) -> None:
        entry = {"ts": time.time(), "event": event, **data}
        with self.path.open("a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
