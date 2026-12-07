#!/usr/bin/env python3
"""rc_f02 争用对打脚本：两名质检同时对同一待脱模件盖章（真实并发 POST）。

用法：
    /tmp/venv/bin/python scripts/race_rc_f02_shore_duel.py [--workers 2]

退出码：
    0  恰好一路成功并升正、另一路被冲突打回，且正式戳仅一行
    1  双双成功 / 双双失败 / 账目出现双戳 → 失败面
    2  环境或造数失败
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--sample-result", choices=["pending", "qualified"], default="qualified")
    args = ap.parse_args()
    workers = max(2, args.workers)

    fd, name = tempfile.mkstemp(suffix=".db", prefix="race_rc_f02_")
    os.close(fd)
    db_path = Path(name)
    db_path.unlink(missing_ok=True)
    os.environ["RESINCAST_DB"] = str(db_path)

    from backend.db import bootstrap, connect
    from fastapi.testclient import TestClient
    from backend.main import app

    bootstrap().close()
    conn = connect(db_path)
    job_result = "合格" if args.sample_result == "qualified" else "待检"
    result_ts = "2025-12-01T00:00:00+00:00" if job_result == "合格" else ""
    cur = conn.execute(
        """
        INSERT INTO casting_jobs
        (job_code, mold_id, recipe_id, pail_id, status, is_trial,
         pour_weight_g, return_weight_g, vacuum_kpa, clamp_ok, archived,
         created_at, updated_at, operator, note)
        VALUES ('RC-F02-DUEL', 1, 1, 1, '待脱模', 0, 1000, 50, 90, 1, 1,
                '2025-12-01T00:00:00+00:00', '2025-12-01T00:00:00+00:00', 'cast01', '')
        """
    )
    job_id = int(cur.lastrowid)
    conn.execute(
        """
        INSERT INTO hardness_samples
        (sample_code, job_id, shored_hb, result, taken_at, resulted_at, operator)
        VALUES ('HB-F02-DUEL', ?, 78.0, ?, '2025-12-01T00:00:00+00:00', ?, 'qa02')
        """,
        (job_id, job_result, result_ts),
    )
    conn.commit()
    conn.close()

    barrier = threading.Barrier(workers)
    results: list[dict] = [{} for _ in range(workers)]
    lock = threading.Lock()

    with TestClient(app) as client:
        tokens = []
        for i in range(workers):
            user = "qa02" if i == 0 else f"qa0{i + 2}"
            r = client.post(
                "/api/login",
                json={"username": user, "password": "qa-demo" if i == 0 else f"{user}-demo"},
            )
            if r.status_code == 200:
                tokens.append(r.json()["token"])
            else:
                # 造数：确保第二路质检账号存在。
                c = connect(db_path)
                c.execute(
                    "INSERT OR IGNORE INTO users (username, password, display_name, role) "
                    "VALUES (?,?,?, 'qa')",
                    (user, f"{user}-demo", f"质检{user}"),
                )
                c.commit()
                c.close()
                r = client.post(
                    "/api/login",
                    json={"username": user, "password": f"{user}-demo"},
                )
                tokens.append(r.json()["token"])

        def call(i: int) -> None:
            barrier.wait(timeout=10)
            resp = client.post(
                f"/api/qa/release/{job_id}", headers={"X-Token": tokens[i]}
            )
            with lock:
                results[i] = {"worker": i, "status": resp.status_code, "body": resp.json()}

        threads = [threading.Thread(target=call, args=(i,)) for i in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

    conn = connect(db_path)
    stamp_rows = conn.execute(
        "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
    ).fetchall()
    job_status = conn.execute(
        "SELECT status FROM casting_jobs WHERE id = ?", (job_id,)
    ).fetchone()[0]
    conn.close()

    ok = [r for r in results if r.get("status") == 200]
    bad = [r for r in results if r.get("status") != 200]

    print(json.dumps({
        "job_id": job_id,
        "sample_result": job_result,
        "workers": workers,
        "responses": results,
        "job_status": job_status,
        "stamp_rows": len(stamp_rows),
        "stamps": [
            {"vacuum": r["vacuum_stamp"], "hardness": r["hardness_stamp"]}
            for r in stamp_rows
        ],
    }, ensure_ascii=False, indent=2))

    if args.sample_result == "pending":
        # 样未回：两路都必须被打回、账目零戳。
        if not bad or len(stamp_rows) != 0:
            print("FAIL: 样未回时不应有成功盖章或戳记", file=sys.stderr)
            return 1
        return 0

    if len(ok) != 1:
        print(f"FAIL: 恰应一路成功，实际成功 {len(ok)} 路", file=sys.stderr)
        return 1
    if len(stamp_rows) != 1:
        print(f"FAIL: 正式戳应仅一行，实际 {len(stamp_rows)} 行", file=sys.stderr)
        return 1
    if int(stamp_rows[0]["hardness_stamp"]) != 1 or int(stamp_rows[0]["vacuum_stamp"]) != 1:
        print("FAIL: 双戳未同时落账", file=sys.stderr)
        return 1
    if job_status != "合格待出":
        print(f"FAIL: 乐正后状态应为合格待出，实际 {job_status}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
