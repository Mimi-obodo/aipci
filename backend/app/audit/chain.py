"""Hash-chained, append-only audit log.

Threat model
------------
The auditor must be able to show that a decision record has not been edited
after the fact. Every row stores the SHA-256 of the canonical JSON of all its
columns (including the previous row's hash). Changing any byte of a stored row
therefore changes its own hash and breaks the link held by the next row.

Append-only
-----------
There is deliberately no UPDATE and no DELETE statement anywhere in this
module. The reviewer's decision is recorded as a *new* entry, not by editing the
original. ``id`` is allocated explicitly before insert so that it can be
included in the hash; that is why the primary key is not left to AUTOINCREMENT
alone.

Why the whole row, including ``id``
-----------------------------------
The brief says the hash covers "every other column including prev_hash". Taking
that literally means ``id`` is covered too. Explicit id allocation makes that
possible without a post-insert update (which would itself be an update path).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

GENESIS_PREV_HASH = "0" * 64

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS audit_entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  input_hash TEXT NOT NULL,
  rule_versions TEXT NOT NULL,
  agent_traces TEXT NOT NULL,
  confidence REAL,
  threshold REAL,
  gate_results TEXT NOT NULL,
  disposition TEXT NOT NULL,
  reviewer_id TEXT,
  reviewer_decision TEXT,
  reviewer_rationale TEXT,
  prev_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL
)
"""

# The exact set of columns covered by entry_hash. Kept as a module constant so
# that insertion and verification cannot drift apart.
HASHED_COLUMNS = (
    "id",
    "case_id",
    "timestamp",
    "input_hash",
    "rule_versions",
    "agent_traces",
    "confidence",
    "threshold",
    "gate_results",
    "disposition",
    "reviewer_id",
    "reviewer_decision",
    "reviewer_rationale",
    "prev_hash",
)

INSERT_SQL = """
INSERT INTO audit_entries (
  id, case_id, timestamp, input_hash, rule_versions, agent_traces,
  confidence, threshold, gate_results, disposition,
  reviewer_id, reviewer_decision, reviewer_rationale,
  prev_hash, entry_hash
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

SELECT_COLUMNS = (
    "id, case_id, timestamp, input_hash, rule_versions, agent_traces, "
    "confidence, threshold, gate_results, disposition, reviewer_id, "
    "reviewer_decision, reviewer_rationale, prev_hash, entry_hash"
)


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def _as_text(value: Any) -> str:
    """Store text columns as text; objects are canonically serialised once.

    The *same* string is both hashed and stored, so a verifier reading the row
    back hashes precisely the bytes that were written.
    """

    if isinstance(value, str):
        return value
    return canonical_json(value)


def compute_entry_hash(entry: dict[str, Any]) -> str:
    payload = {column: entry[column] for column in HASHED_COLUMNS}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class AuditChain:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        self._lock = threading.Lock()

    # -- connection helpers -------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.execute(CREATE_TABLE_SQL)

    # -- append -------------------------------------------------------------

    def append(
        self,
        *,
        case_id: str,
        timestamp: str,
        input_hash: str,
        rule_versions: Any,
        agent_traces: Any,
        confidence: Optional[float],
        threshold: Optional[float],
        gate_results: Any,
        disposition: str,
        reviewer_id: Optional[str] = None,
        reviewer_decision: Optional[str] = None,
        reviewer_rationale: Optional[str] = None,
    ) -> int:
        """Append one entry. The only write path in the system."""

        rule_versions_text = _as_text(rule_versions)
        agent_traces_text = _as_text(agent_traces)
        gate_results_text = _as_text(gate_results)

        with self._lock:
            conn = self._connect()
            try:
                conn.isolation_level = None  # explicit transaction control
                conn.execute("BEGIN IMMEDIATE")
                max_row = conn.execute(
                    "SELECT MAX(id) AS max_id FROM audit_entries"
                ).fetchone()
                next_id = (max_row["max_id"] or 0) + 1
                last_row = conn.execute(
                    "SELECT entry_hash FROM audit_entries ORDER BY id DESC LIMIT 1"
                ).fetchone()
                prev_hash = (
                    last_row["entry_hash"] if last_row is not None
                    else GENESIS_PREV_HASH
                )

                entry = {
                    "id": next_id,
                    "case_id": case_id,
                    "timestamp": timestamp,
                    "input_hash": input_hash,
                    "rule_versions": rule_versions_text,
                    "agent_traces": agent_traces_text,
                    "confidence": confidence,
                    "threshold": threshold,
                    "gate_results": gate_results_text,
                    "disposition": disposition,
                    "reviewer_id": reviewer_id,
                    "reviewer_decision": reviewer_decision,
                    "reviewer_rationale": reviewer_rationale,
                    "prev_hash": prev_hash,
                }
                entry_hash = compute_entry_hash(entry)
                conn.execute(
                    INSERT_SQL,
                    (
                        entry["id"],
                        entry["case_id"],
                        entry["timestamp"],
                        entry["input_hash"],
                        entry["rule_versions"],
                        entry["agent_traces"],
                        entry["confidence"],
                        entry["threshold"],
                        entry["gate_results"],
                        entry["disposition"],
                        entry["reviewer_id"],
                        entry["reviewer_decision"],
                        entry["reviewer_rationale"],
                        entry["prev_hash"],
                        entry_hash,
                    ),
                )
                conn.execute("COMMIT")
                return next_id
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    # -- reads --------------------------------------------------------------

    def get_entry(self, entry_id: int) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                f"SELECT {SELECT_COLUMNS} FROM audit_entries WHERE id = ?",
                (entry_id,),
            ).fetchone()
        finally:
            conn.close()
        return dict(row) if row is not None else None

    def find_by_case(self, case_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT {SELECT_COLUMNS} FROM audit_entries "
                "WHERE case_id = ? ORDER BY id ASC",
                (case_id,),
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def list_entries(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT {SELECT_COLUMNS} FROM audit_entries "
                "ORDER BY id ASC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def count(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS n FROM audit_entries").fetchone()
        finally:
            conn.close()
        return int(row["n"])

    # -- verification -------------------------------------------------------

    def verify_chain(self) -> Optional[int]:
        """Return the id of the first broken link, or ``None`` if intact.

        A link is broken when (a) the stored prev_hash does not equal the
        preceding entry's entry_hash, (b) the first entry's prev_hash is not the
        genesis value, or (c) the stored entry_hash does not equal a fresh hash
        of the stored columns. A single altered byte trips (c).
        """

        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT {SELECT_COLUMNS} FROM audit_entries ORDER BY id ASC"
            ).fetchall()
        finally:
            conn.close()

        expected_prev = GENESIS_PREV_HASH
        for row in rows:
            entry = dict(row)
            if entry["prev_hash"] != expected_prev:
                return entry["id"]
            if compute_entry_hash(entry) != entry["entry_hash"]:
                return entry["id"]
            expected_prev = entry["entry_hash"]
        return None
