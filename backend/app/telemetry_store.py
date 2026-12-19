"""Persistent SQLite Operations Store for:
1. Persistent Session Context Graph (Customer / FaceFit / Rx / Cart / Memory)
2. Step-Level Trace & Unit Economics Telemetry (Tokens, Cost in USD/INR, Latency, Routing, Guard Verdicts)
3. Post-Deploy Failure-to-Eval Capture Queue (auto-captures flagged/blocked/unverified turns)
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import settings
from .guard_policy import redact_pii


def _sanitize_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        clean, _ = redact_pii(obj)
        return clean
    if isinstance(obj, list):
        return [_sanitize_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_obj(v) for k, v in obj.items()}
    return obj


class TelemetryStore:
    def __init__(self, db_path: Path | None = None) -> None:
        base_dir = Path(settings.data_cache_dir)
        base_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path or (base_dir / "visioncart_ops.db")
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS session_context (
                    session_id TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL,
                    face_json TEXT,
                    rx_json TEXT,
                    budget_limit REAL,
                    turns_json TEXT
                );

                CREATE TABLE IF NOT EXISTS turn_traces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    model_used TEXT NOT NULL,
                    routing_reason TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    cost_inr REAL NOT NULL DEFAULT 0.0,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    grounding_verified INTEGER NOT NULL DEFAULT 1,
                    cart_verified INTEGER NOT NULL DEFAULT 1,
                    guard_verdict TEXT NOT NULL DEFAULT 'ALLOW',
                    guard_tier TEXT NOT NULL DEFAULT 'LOW',
                    hitl_required INTEGER NOT NULL DEFAULT 0,
                    trace_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS failure_eval_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    failure_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    details TEXT NOT NULL,
                    expected_behavior TEXT NOT NULL,
                    eval_case_json TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    # ── 1. Persistent Context Graph & Memory ──

    def save_session_context(
        self,
        *,
        session_id: str,
        face_dict: dict[str, Any] | None = None,
        rx_dict: dict[str, Any] | None = None,
        budget_limit: float | None = None,
        turns: list[dict[str, Any]] | None = None,
    ) -> None:
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO session_context (session_id, updated_at, face_json, rx_json, budget_limit, turns_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        updated_at = excluded.updated_at,
                        face_json = COALESCE(excluded.face_json, session_context.face_json),
                        rx_json = COALESCE(excluded.rx_json, session_context.rx_json),
                        budget_limit = COALESCE(excluded.budget_limit, session_context.budget_limit),
                        turns_json = COALESCE(excluded.turns_json, session_context.turns_json)
                    """,
                    (
                        session_id,
                        self._now_iso(),
                        json.dumps(_sanitize_obj(face_dict)) if face_dict is not None else None,
                        json.dumps(_sanitize_obj(rx_dict)) if rx_dict is not None else None,
                        budget_limit,
                        json.dumps(_sanitize_obj(turns[-8:])) if turns is not None else None,
                    ),
                )
        except Exception:
            pass

    def load_session_context(self, session_id: str) -> dict[str, Any] | None:
        try:
            with self._lock, self._connect() as conn:
                row = conn.execute(
                    "SELECT face_json, rx_json, budget_limit, turns_json, updated_at FROM session_context WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if not row:
                    return None
                return {
                    "face": json.loads(row["face_json"]) if row["face_json"] else None,
                    "rx": json.loads(row["rx_json"]) if row["rx_json"] else None,
                    "budget_limit": row["budget_limit"],
                    "turns": json.loads(row["turns_json"]) if row["turns_json"] else [],
                    "updated_at": row["updated_at"],
                }
        except Exception:
            return None

    # ── 2. Step-Level Trace & Unit Economics Telemetry ──

    def record_turn_trace(
        self,
        *,
        session_id: str,
        mode: str,
        prompt: str,
        model_used: str,
        routing_reason: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        cost_inr: float,
        latency_ms: int,
        grounding_verified: bool,
        cart_verified: bool,
        guard_verdict: str,
        guard_tier: str,
        hitl_required: bool,
        trace_steps: list[dict[str, Any]],
    ) -> None:
        safe_prompt, _ = redact_pii(prompt[:500])
        safe_trace = _sanitize_obj(trace_steps)
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO turn_traces (
                        created_at, session_id, mode, prompt, model_used, routing_reason,
                        input_tokens, output_tokens, cost_usd, cost_inr, latency_ms,
                        grounding_verified, cart_verified, guard_verdict, guard_tier,
                        hitl_required, trace_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        self._now_iso(),
                        session_id,
                        mode,
                        safe_prompt,
                        model_used,
                        routing_reason,
                        int(input_tokens),
                        int(output_tokens),
                        round(float(cost_usd), 6),
                        round(float(cost_inr), 4),
                        int(latency_ms),
                        1 if grounding_verified else 0,
                        1 if cart_verified else 0,
                        guard_verdict,
                        guard_tier,
                        1 if hitl_required else 0,
                        json.dumps(safe_trace),
                    ),
                )
        except Exception:
            pass

    def get_recent_traces(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, session_id, mode, prompt, model_used, routing_reason,
                       input_tokens, output_tokens, cost_usd, cost_inr, latency_ms,
                       grounding_verified, cart_verified, guard_verdict, guard_tier,
                       hitl_required, trace_json
                FROM turn_traces
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, min(limit, 100)),),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["grounding_verified"] = bool(d["grounding_verified"])
                d["cart_verified"] = bool(d["cart_verified"])
                d["hitl_required"] = bool(d["hitl_required"])
                d["trace"] = json.loads(d.pop("trace_json") or "[]")
                out.append(d)
            return out

    def get_ops_summary(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_turns,
                    COALESCE(AVG(latency_ms), 0) AS avg_latency_ms,
                    COALESCE(AVG(cost_inr), 0) AS avg_cost_inr,
                    COALESCE(SUM(cost_inr), 0) AS total_cost_inr,
                    COALESCE(SUM(input_tokens), 0) AS total_input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS total_output_tokens,
                    COALESCE(SUM(CASE WHEN guard_verdict = 'BLOCK' THEN 1 ELSE 0 END), 0) AS guard_blocks,
                    COALESCE(SUM(CASE WHEN hitl_required = 1 THEN 1 ELSE 0 END), 0) AS hitl_escalations,
                    COALESCE(SUM(CASE WHEN cart_verified = 1 THEN 1 ELSE 0 END), 0) AS verified_turns,
                    COALESCE(SUM(CASE WHEN model_used LIKE '%nova-lite%' THEN 1 ELSE 0 END), 0) AS fast_routed_turns
                FROM turn_traces
                """
            ).fetchone()
            fail_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM failure_eval_queue"
            ).fetchone()["cnt"]
            sessions_persisted = conn.execute(
                "SELECT COUNT(*) AS cnt FROM session_context"
            ).fetchone()["cnt"]
            d = dict(row) if row else {}
            d["avg_latency_ms"] = round(float(d.get("avg_latency_ms", 0)), 1)
            d["avg_cost_inr"] = round(float(d.get("avg_cost_inr", 0)), 4)
            d["total_cost_inr"] = round(float(d.get("total_cost_inr", 0)), 4)
            d["captured_failures"] = int(fail_count)
            d["persisted_sessions"] = int(sessions_persisted)
            return d

    # ── 3. Post-Deploy Failure-to-Eval Capture Queue ──

    def record_failure(
        self,
        *,
        session_id: str,
        prompt: str,
        failure_type: str,
        severity: str,
        details: str,
        expected_behavior: str,
        mode: str = "eyewear",
    ) -> int:
        safe_prompt, _ = redact_pii(prompt[:500])
        safe_details, _ = redact_pii(details[:500])
        eval_case = {
            "id": f"captured-{int(datetime.now(timezone.utc).timestamp())}",
            "prompt": safe_prompt,
            "mode": mode,
            "failure_type": failure_type,
            "severity": severity,
            "expected_behavior": expected_behavior,
            "observed_details": safe_details,
        }
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO failure_eval_queue (
                    created_at, session_id, prompt, failure_type, severity,
                    details, expected_behavior, eval_case_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._now_iso(),
                    session_id,
                    safe_prompt,
                    failure_type,
                    severity,
                    safe_details,
                    expected_behavior[:300],
                    json.dumps(eval_case),
                ),
            )
            return int(cur.lastrowid or 0)

    def get_failures(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, session_id, prompt, failure_type, severity,
                       details, expected_behavior, eval_case_json
                FROM failure_eval_queue
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["eval_case"] = json.loads(d.pop("eval_case_json") or "{}")
                out.append(d)
            return out
