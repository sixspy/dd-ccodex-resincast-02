"""rc_f02 测试夹具工具：每例独立临时库与造数辅助。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from backend.db import connect, init_schema, load_seed, utc_now


def fresh_db() -> tuple[Any, Path]:
    fd, name = tempfile.mkstemp(suffix=".db", prefix="rc_f02_")
    os.close(fd)
    path = Path(name)
    path.unlink(missing_ok=True)
    conn = connect(path)
    init_schema(conn)
    load_seed(conn)
    return conn, path


def job_by_code(conn, code: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM casting_jobs WHERE job_code = ?", (code,)
    ).fetchone()
    assert row is not None, f"缺少工单 {code}"
    return {k: row[k] for k in row.keys()}


def sample_by_code(conn, code: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM hardness_samples WHERE sample_code = ?", (code,)
    ).fetchone()
    assert row is not None, f"缺少硬度样 {code}"
    return {k: row[k] for k in row.keys()}


def stamps_for(conn, job_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
    ).fetchone()
    return {k: row[k] for k in row.keys()} if row else None


def insert_demold_job(
    conn,
    *,
    job_code: str,
    mold_id: int = 1,
    recipe_id: int = 1,
    pail_id: int | None = 1,
    vacuum_kpa: float = 90.0,
) -> int:
    now = utc_now()
    cur = conn.execute(
        """
        INSERT INTO casting_jobs
        (job_code, mold_id, recipe_id, pail_id, status, is_trial,
         pour_weight_g, return_weight_g, vacuum_kpa, clamp_ok, archived,
         created_at, updated_at, operator, note)
        VALUES (?,?,?,?, '待脱模', 0, 1000, 50, ?, 1, 1, ?, ?, 'cast01', '')
        """,
        (job_code, mold_id, recipe_id, pail_id, vacuum_kpa, now, now),
    )
    conn.commit()
    return int(cur.lastrowid)


def insert_sample(
    conn,
    *,
    sample_code: str,
    job_id: int,
    result: str,
    operator: str = "qa02",
    resulted: bool = True,
    shored_hb: float | None = 78.0,
) -> int:
    now = utc_now()
    resulted_at = now if resulted else ""
    cur = conn.execute(
        """
        INSERT INTO hardness_samples
        (sample_code, job_id, shored_hb, result, taken_at, resulted_at, operator)
        VALUES (?,?,?,?,?,?,?)
        """,
        (sample_code, job_id, shored_hb, result, now, resulted_at, operator),
    )
    conn.commit()
    return int(cur.lastrowid)


def insert_stamps(conn, job_id: int, *, vacuum: int = 1, hardness: int = 1) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO release_stamps "
        "(job_id, vacuum_stamp, hardness_stamp, stamped_at, operator) "
        "VALUES (?,?,?,?, 'qa02')",
        (job_id, vacuum, hardness, utc_now()),
    )
    conn.commit()


def ensure_qa_user(conn, username: str) -> None:
    row = conn.execute(
        "SELECT id FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row:
        return
    conn.execute(
        "INSERT INTO users (username, password, display_name, role) "
        "VALUES (?,?,?, 'qa')",
        (username, f"{username}-demo", f"质检{username}"),
    )
    conn.commit()
