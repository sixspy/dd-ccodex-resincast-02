"""硬度样采集、结果回填与放行戳。"""
from __future__ import annotations

import sqlite3
import threading
from typing import Any

from backend.config import JOB_STATUS_DEMOLD, JOB_STATUS_RELEASE
from backend.db import row_to_dict, utc_now
from backend.rules import RuleError, require_non_empty, require_positive
from backend import validators as vld

# 同一连接上串行化「读状态 → 写戳 → 升正」，避免共享连接的两路线程双双成功。
_RELEASE_LOCK = threading.RLock()


def list_samples(
    conn: sqlite3.Connection, job_id: int | None = None
) -> list[dict[str, Any]]:
    if job_id:
        rows = conn.execute(
            """
            SELECT s.*, j.job_code,
                   (SELECT rs.hardness_stamp FROM release_stamps rs
                    WHERE rs.job_id = s.job_id LIMIT 1) AS formal_hardness_stamp
            FROM hardness_samples s
            JOIN casting_jobs j ON j.id = s.job_id
            WHERE s.job_id = ?
            ORDER BY s.id DESC
            """,
            (job_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT s.*, j.job_code,
                   (SELECT rs.hardness_stamp FROM release_stamps rs
                    WHERE rs.job_id = s.job_id LIMIT 1) AS formal_hardness_stamp
            FROM hardness_samples s
            JOIN casting_jobs j ON j.id = s.job_id
            ORDER BY s.id DESC
            LIMIT 120
            """
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def take_sample(
    conn: sqlite3.Connection,
    *,
    sample_code: str,
    job_id: int,
    operator: str,
) -> dict[str, Any]:
    code = vld.lint_sample_code(require_non_empty(sample_code, "样号不能为空"))
    job = conn.execute(
        "SELECT * FROM casting_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if not job:
        raise RuleError("工单不存在")
    dup = conn.execute(
        "SELECT id FROM hardness_samples WHERE sample_code = ?", (code,)
    ).fetchone()
    if dup:
        raise RuleError("样号重复")
    now = utc_now()
    cur = conn.execute(
        """
        INSERT INTO hardness_samples
        (sample_code, job_id, taken_at, operator, result)
        VALUES (?,?,?,?, '待检')
        """,
        (code, job_id, now, operator),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM hardness_samples WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def record_result(
    conn: sqlite3.Connection,
    *,
    sample_id: int,
    shored_hb: float,
    passed: bool,
    operator: str,
) -> dict[str, Any]:
    hb = vld.check_hardness(require_positive(shored_hb, "硬度读数须为正"))
    row = conn.execute(
        "SELECT * FROM hardness_samples WHERE id = ?", (sample_id,)
    ).fetchone()
    if not row:
        raise RuleError("硬度样不存在")
    result = "合格" if passed else "不合格"
    now = utc_now()
    conn.execute(
        """
        UPDATE hardness_samples
        SET shored_hb = ?, result = ?, resulted_at = ?, operator = ?
        WHERE id = ?
        """,
        (hb, result, now, operator, sample_id),
    )
    conn.commit()
    return row_to_dict(
        conn.execute(
            "SELECT * FROM hardness_samples WHERE id = ?", (sample_id,)
        ).fetchone()
    )  # type: ignore[return-value]


def release_blocker(conn: sqlite3.Connection, job_id: int) -> str | None:
    """回样闸：样未回 / 未签字 / 不合格，任一即打回整单。返回打回原因或 None。"""
    rows = conn.execute(
        "SELECT result, resulted_at FROM hardness_samples WHERE job_id = ?",
        (job_id,),
    ).fetchall()
    if not rows:
        return "无硬度回样，禁止盖脱模合格"
    if any(r["result"] == "待检" for r in rows):
        return "硬度样未全部回传，禁止盖脱模合格"
    if any(not str(r["resulted_at"]).strip() for r in rows):
        return "硬度回样未经质检签字，禁止盖脱模合格"
    if any(r["result"] != "合格" for r in rows):
        return "硬度回样不合格，禁止盖脱模合格"
    return None


def _upsert_formal_stamps(
    conn: sqlite3.Connection, job_id: int, operator: str, now: str
) -> None:
    conn.execute(
        """
        INSERT INTO release_stamps
        (job_id, vacuum_stamp, hardness_stamp, stamped_at, operator)
        VALUES (?, 1, 1, ?, ?)
        ON CONFLICT(job_id) DO UPDATE SET
          vacuum_stamp = 1,
          hardness_stamp = 1,
          stamped_at = excluded.stamped_at,
          operator = excluded.operator
        """,
        (job_id, now, operator),
    )


def try_mark_release(
    conn: sqlite3.Connection, job_id: int, operator: str
) -> dict[str, Any]:
    """甲写法：回样齐套才盖章；盖章 + 双戳 + 状态升正在同一事务内。

    样未回则整单打回，正式合格章栏零改。进程锁 + BEGIN IMMEDIATE 保证同一件
    只准一次升正：共享连接的两路线程、跨连接的两路请求都不会双双成功。
    """
    with _RELEASE_LOCK:
        started = not conn.in_transaction
        try:
            if started:
                conn.execute("BEGIN IMMEDIATE")
            job = conn.execute(
                "SELECT * FROM casting_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if not job:
                raise RuleError("工单不存在")
            if job["status"] == JOB_STATUS_RELEASE:
                raise RuleError("该工单已合格待出，禁止重复盖章")
            if job["status"] != JOB_STATUS_DEMOLD:
                raise RuleError("须先进入待脱模才可盖脱模合格")
            blocker = release_blocker(conn, job_id)
            if blocker:
                raise RuleError(blocker)
            if int(job["hardness_prefilled"]):
                raise RuleError("存在未盖章的硬度预填")
            now = utc_now()
            _upsert_formal_stamps(conn, job_id, operator, now)
            conn.execute(
                """
                UPDATE casting_jobs
                SET status = ?, updated_at = ?, operator = ?
                WHERE id = ?
                """,
                (JOB_STATUS_RELEASE, now, operator, job_id),
            )
            from backend.casting import jobs as job_svc

            job_svc.append_timeline(conn, job_id, "合格待出", "脱模合格并进入待出库")
            conn.commit()
        except Exception:
            if started:
                conn.rollback()
            raise
        from backend.casting import jobs as job_svc

        return job_svc.get_job(conn, job_id)


def stamp_release(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    vacuum: bool,
    hardness: bool,
    operator: str,
) -> dict[str, Any]:
    """显式盖戳。请求硬度戳时须先过回样闸；样未回一律打回，正式栏零改。"""
    with _RELEASE_LOCK:
        job = conn.execute(
            "SELECT * FROM casting_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if not job:
            raise RuleError("工单不存在")
        if hardness:
            if job["status"] not in (JOB_STATUS_DEMOLD, JOB_STATUS_RELEASE):
                raise RuleError("须先进入待脱模才可盖脱模合格")
            blocker = release_blocker(conn, job_id)
            if blocker:
                raise RuleError(blocker)
            if int(job["hardness_prefilled"]):
                raise RuleError("存在未盖章的硬度预填")
        conn.execute(
            "INSERT INTO release_stamps (job_id) VALUES (?) "
            "ON CONFLICT(job_id) DO NOTHING",
            (job_id,),
        )
        row = conn.execute(
            "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
        ).fetchone()
        now = utc_now()
        conn.execute(
            """
            UPDATE release_stamps
            SET vacuum_stamp = ?, hardness_stamp = ?, stamped_at = ?, operator = ?
            WHERE job_id = ?
            """,
            (
                1 if vacuum else int(row["vacuum_stamp"]),
                1 if hardness else int(row["hardness_stamp"]),
                now,
                operator,
                job_id,
            ),
        )
        conn.commit()
    return row_to_dict(
        conn.execute(
            "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
        ).fetchone()
    )  # type: ignore[return-value]
