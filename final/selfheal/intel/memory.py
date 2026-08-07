"""Failure memory: every diagnosed incident is stored with an embedding of its
distilled log; new failures retrieve their nearest past incidents into context.
SQLite + numpy cosine search — no external vector DB needed at this scale.
"""

import json
import sqlite3
import time

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    repo TEXT NOT NULL,
    run_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    root_cause TEXT NOT NULL,
    fix_summary TEXT,
    resolved INTEGER DEFAULT 0,
    distilled_log TEXT NOT NULL,
    embedding TEXT NOT NULL
);
"""


class FailureMemory:
    def __init__(self, db_path: str, provider=None):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.provider = provider  # needs .embed(); memory is read-only without it

    def _embed(self, text: str) -> list[float] | None:
        if self.provider is None:
            return None
        try:
            return self.provider.embed([text[:8000]])[0]
        except Exception:
            return None

    def store(
        self,
        repo: str,
        run_id: int,
        category: str,
        root_cause: str,
        distilled_log: str,
        fix_summary: str | None = None,
        resolved: bool = False,
    ) -> None:
        vec = self._embed(distilled_log)
        if vec is None:
            return
        self.conn.execute(
            "INSERT INTO failures (ts, repo, run_id, category, root_cause, fix_summary, resolved, distilled_log, embedding)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (time.time(), repo, run_id, category, root_cause, fix_summary, int(resolved), distilled_log, json.dumps(vec)),
        )
        self.conn.commit()

    def similar(self, repo: str, distilled_log: str, k: int = 3, min_similarity: float = 0.6) -> list[dict]:
        vec = self._embed(distilled_log)
        if vec is None:
            return []
        rows = self.conn.execute(
            "SELECT category, root_cause, fix_summary, resolved, embedding FROM failures WHERE repo = ?",
            (repo,),
        ).fetchall()
        if not rows:
            return []
        q = np.array(vec)
        qn = q / (np.linalg.norm(q) or 1.0)
        scored = []
        for row in rows:
            v = np.array(json.loads(row["embedding"]))
            sim = float(np.dot(qn, v / (np.linalg.norm(v) or 1.0)))
            if sim >= min_similarity:
                scored.append(
                    {
                        "category": row["category"],
                        "root_cause": row["root_cause"],
                        "fix_summary": row["fix_summary"],
                        "resolved": bool(row["resolved"]),
                        "similarity": sim,
                    }
                )
        scored.sort(key=lambda d: d["similarity"], reverse=True)
        return scored[:k]
