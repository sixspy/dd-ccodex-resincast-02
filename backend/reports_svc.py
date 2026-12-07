"""班组报表与汇总导出（只读）。"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.casting import jobs as job_svc


def qualified_release_jobs(conn: sqlite3.Connection) -> list[int]:
    """真正合格的放行件：状态为合格待出，且存在质检签字合格的硬度回样。

    样袋未回 / 未签字 / 不合格的，一律不得计入合格待出——即便有人把状态或
    戳记越过门禁写脏，报表也只认签字齐套的那部分。
    """
    rows = conn.execute(
        """
        SELECT j.id
        FROM casting_jobs j
        WHERE j.status = '合格待出'
          AND EXISTS (
            SELECT 1 FROM hardness_samples s
            WHERE s.job_id = j.id
              AND s.result = '合格'
              AND TRIM(s.resulted_at) <> ''
          )
        """
    ).fetchall()
    return [int(r[0]) for r in rows]


def daily_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    buckets = job_svc.metrics_buckets(conn)
    # 合格待出只认签字齐套的；未回样不入账。
    buckets["release_ready"] = len(qualified_release_jobs(conn))
    buckets["total_active"] = sum(
        buckets[k] for k in ("pouring", "curing", "demold_pending", "release_ready")
    )
    pending_hardness = conn.execute(
        "SELECT COUNT(*) FROM hardness_samples WHERE result = '待检'"
    ).fetchone()[0]
    trials = conn.execute(
        "SELECT COUNT(*) FROM casting_jobs WHERE is_trial = 1"
    ).fetchone()[0]
    scrap = conn.execute(
        "SELECT COUNT(*) FROM casting_jobs WHERE status IN ('整模报废','影子隔离')"
    ).fetchone()[0]
    return {
        "buckets": buckets,
        "pending_hardness_samples": int(pending_hardness),
        "trial_jobs": int(trials),
        "scrap_or_shadow": int(scrap),
    }


def mold_utilization(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT m.mold_code, m.status, COUNT(c.id) AS claim_count
        FROM molds m
        LEFT JOIN mold_claims c ON c.mold_id = m.id
        GROUP BY m.id
        ORDER BY claim_count DESC
        """
    ).fetchall()
    return [{k: r[k] for k in r.keys()} for r in rows]


def pail_turnover(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT pail_code, gross_kg, remain_kg,
               ROUND(100.0 * remain_kg / gross_kg, 1) AS remain_pct
        FROM resin_pails
        ORDER BY remain_pct ASC
        """
    ).fetchall()
    return [{k: r[k] for k in r.keys()} for r in rows]


def bay_heatmap(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT bay_code, zone, status, probe_ok, target_c
        FROM cure_bays ORDER BY zone, bay_code
        """
    ).fetchall()
    out = []
    for r in rows:
        row = {k: r[k] for k in r.keys()}
        row["heat"] = 1.0 if r["status"] == "固化中" else 0.2
        if not int(r["probe_ok"]):
            row["heat"] = 0.0
        out.append(row)
    return out


def compose_shift_report(conn: sqlite3.Connection) -> dict[str, Any]:
    return {
        "summary": daily_summary(conn),
        "molds": mold_utilization(conn),
        "pails": pail_turnover(conn),
        "bays": bay_heatmap(conn),
    }
