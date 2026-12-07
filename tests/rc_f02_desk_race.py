"""rc_f02 · 争用失败测：两名质检同时对同一待脱模件盖章。

失败面：无锁双双成功 —— 同一待脱模件被盖出两张正式合格章（或两次升正），
工单页与硬度页出现两份互相独立的放行账。正确口径：同一件只准一次原子升正，
另一路必须被判冲突打回，正式栏与影子稿匣都不得双写。

先见红，再改实现。
"""
from __future__ import annotations

import threading
from typing import Any

import pytest

from backend.casting import jobs as job_svc
from backend.config import JOB_STATUS_DEMOLD, JOB_STATUS_RELEASE
from backend.db import connect
from backend.qa import hardness as qa
from backend.rules import RuleError
from tests.rc_f02_fixtures import (
    fresh_db,
    insert_sample,
    stamps_for,
)


def _make_ready_job(db_path) -> int:
    """造一个待脱模 + 回样合格且已签字的工单。"""
    conn = connect(db_path)
    job_id = int(
        conn.execute(
            """
            INSERT INTO casting_jobs
            (job_code, mold_id, recipe_id, pail_id, status, is_trial,
             pour_weight_g, return_weight_g, vacuum_kpa, clamp_ok, archived,
             created_at, updated_at, operator, note)
            VALUES ('RC-F02-RACE-DUEL', 1, 1, 1, '待脱模', 0,
                    1000, 50, 90, 1, 1,
                    '2025-12-01T00:00:00+00:00', '2025-12-01T00:00:00+00:00',
                    'cast01', '')
            """
        ).lastrowid
    )
    conn.execute(
        """
        INSERT INTO hardness_samples
        (sample_code, job_id, shored_hb, result, taken_at, resulted_at, operator)
        VALUES ('HB-F02-RACE-DUEL', ?, 78.0, '合格',
                '2025-12-01T00:00:00+00:00', '2025-12-01T00:00:00+00:00', 'qa02')
        """,
        (job_id,),
    )
    conn.commit()
    conn.close()
    return job_id


def _duel(db_path, job_id: int, workers: int = 2) -> list[dict[str, Any]]:
    """两路质检同时 atomically 释放同一件；每路独立连接。"""
    barrier = threading.Barrier(workers)
    out: list[dict[str, Any]] = [{} for _ in range(workers)]
    lock = threading.Lock()

    def run(i: int) -> None:
        conn = connect(db_path)
        try:
            barrier.wait(timeout=10)
            job = qa.try_mark_release(conn, job_id, f"qa0{i + 2}")
            outcome = {"ok": True, "status": job["status"], "worker": i}
        except RuleError as exc:
            outcome = {"ok": False, "error": str(exc), "worker": i}
        finally:
            conn.close()
        with lock:
            out[i] = outcome

    threads = [threading.Thread(target=run, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    return out


def test_two_qa_duel_only_one_wins(tmp_path):
    """争用：两路同时升正，恰好一路成功、一路冲突，不得双双成功。"""
    db_path = tmp_path / "race.sqlite3"
    conn, _ = fresh_db()
    # 用 fresh_db 的 schema，另存到 tmp 路径下供线程各自连接。
    conn.close()
    from backend.db import bootstrap

    boot = bootstrap(db_path)
    boot.close()
    job_id = _make_ready_job(db_path)

    results = _duel(db_path, job_id)
    winners = [r for r in results if r.get("ok")]
    losers = [r for r in results if not r.get("ok")]

    assert len(winners) == 1, f"双双成功即失败面：{results}"
    assert len(losers) == 1, results
    assert "冲突" in losers[0]["error"] or "已" in losers[0]["error"]

    check = connect(db_path)
    job = job_svc.get_job(check, job_id)
    assert job["status"] == JOB_STATUS_RELEASE
    stamp = stamps_for(check, job_id)
    assert stamp is not None
    assert int(stamp["hardness_stamp"]) == 1
    # 正式戳只有一行（唯一约束/单写）。
    n = check.execute(
        "SELECT COUNT(*) FROM release_stamps WHERE job_id = ?", (job_id,)
    ).fetchone()[0]
    assert n == 1
    check.close()


def test_two_qa_duel_on_pending_job_both_blocked(tmp_path):
    """样未回时两路对打，两路都被硬度闸打回，正式栏零改。"""
    db_path = tmp_path / "race_pending.sqlite3"
    from backend.db import bootstrap

    boot = bootstrap(db_path)
    boot.close()

    conn = connect(db_path)
    job_id = int(
        conn.execute(
            """
            INSERT INTO casting_jobs
            (job_code, mold_id, recipe_id, pail_id, status, is_trial,
             pour_weight_g, return_weight_g, vacuum_kpa, clamp_ok, archived,
             created_at, updated_at, operator, note)
            VALUES ('RC-F02-RACE-PENDING', 1, 1, 1, '待脱模', 0,
                    1000, 50, 90, 1, 1,
                    '2025-12-01T00:00:00+00:00', '2025-12-01T00:00:00+00:00',
                    'cast01', '')
            """
        ).lastrowid
    )
    conn.execute(
        """
        INSERT INTO hardness_samples
        (sample_code, job_id, result, taken_at, resulted_at, operator)
        VALUES ('HB-F02-RACE-PENDING', ?, '待检', '2025-12-01T00:00:00+00:00', '', 'qa02')
        """,
        (job_id,),
    )
    conn.commit()
    conn.close()

    results = _duel(db_path, job_id)
    assert all(not r.get("ok") for r in results), results

    check = connect(db_path)
    assert job_svc.get_job(check, job_id)["status"] == JOB_STATUS_DEMOLD
    assert stamps_for(check, job_id) is None
    check.close()
