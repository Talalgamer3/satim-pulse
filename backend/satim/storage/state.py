"""SQLite operator state store for triage status updates and audit history (DL-002 / FR-X1)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

VALID_STATUSES: frozenset[str] = frozenset(
    {"open", "acknowledged", "in_progress", "resolved", "dismissed"}
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS triage_state (
    triage_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    assignee TEXT,
    note TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    triage_id TEXT NOT NULL,
    action TEXT NOT NULL,
    old_status TEXT,
    new_status TEXT,
    assignee TEXT,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_log_triage_id
    ON audit_log (triage_id, id DESC);
"""


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _validate_clean_field(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    assert_clean(cleaned)
    if contains_pan(cleaned) or "masked_pan" in cleaned.lower():
        raise ValueError(f"PAN-like pattern is not permitted in {field_name}")
    return cleaned


class OperatorStateStore:
    """Persistent SQLite store for mutable operator triage actions and audit logs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript(_SCHEMA_SQL)
            conn.commit()

    def update_triage(
        self,
        triage_id: str,
        status: str,
        assignee: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Validate and persist a triage status update plus an immutable audit log entry."""
        clean_id = _validate_clean_field(triage_id, "triage_id")
        if not clean_id:
            raise ValueError("triage_id must be a non-empty string")

        norm_status = str(status).strip().lower()
        if norm_status not in VALID_STATUSES:
            allowed = ", ".join(sorted(VALID_STATUSES))
            raise ValueError(f"Invalid status {status!r}; expected one of: {allowed}")

        clean_assignee = _validate_clean_field(assignee, "assignee")
        clean_note = _validate_clean_field(note, "note")
        now_iso = _utc_now_iso()

        with closing(self._connect()) as conn:
            cur = conn.execute(
                "SELECT status, assignee, note FROM triage_state WHERE triage_id = ?",
                (clean_id,),
            )
            existing = cur.fetchone()
            old_status = str(existing["status"]) if existing is not None else "open"
            action = "status_update" if norm_status != old_status else "note_update"

            conn.execute(
                """
                INSERT INTO triage_state (triage_id, status, assignee, note, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(triage_id) DO UPDATE SET
                    status = excluded.status,
                    assignee = excluded.assignee,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (clean_id, norm_status, clean_assignee, clean_note, now_iso),
            )
            conn.execute(
                """
                INSERT INTO audit_log (
                    triage_id, action, old_status, new_status, assignee, note, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (clean_id, action, old_status, norm_status, clean_assignee, clean_note, now_iso),
            )
            conn.commit()

        return {
            "triage_id": clean_id,
            "status": norm_status,
            "assignee": clean_assignee,
            "note": clean_note,
            "updated_at": now_iso,
        }

    def get_all_states(self) -> dict[str, dict[str, Any]]:
        """Return mapping of ``triage_id`` to current persisted operator state."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT triage_id, status, assignee, note, updated_at
                FROM triage_state
                ORDER BY triage_id ASC
                """
            ).fetchall()
        return {
            str(row["triage_id"]): {
                "triage_id": str(row["triage_id"]),
                "status": str(row["status"]),
                "assignee": row["assignee"],
                "note": row["note"],
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        }

    def get_audit_log(
        self,
        triage_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Return newest-first operator audit entries, optionally filtered by ``triage_id``."""
        safe_limit = max(1, min(int(limit), 500))
        with closing(self._connect()) as conn:
            if triage_id is not None:
                rows = conn.execute(
                    """
                    SELECT id, triage_id, action, old_status, new_status,
                           assignee, note, created_at
                    FROM audit_log
                    WHERE triage_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (str(triage_id).strip(), safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, triage_id, action, old_status, new_status,
                           assignee, note, created_at
                    FROM audit_log
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "triage_id": str(row["triage_id"]),
                "action": str(row["action"]),
                "old_status": row["old_status"],
                "new_status": row["new_status"],
                "assignee": row["assignee"],
                "note": row["note"],
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]
