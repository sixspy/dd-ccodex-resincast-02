"""班组报表 API。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_smoke import _login, client  # noqa: F401


def test_shift_report(client: TestClient):
    h = _login(client)
    r = client.get("/api/reports/shift", headers=h)
    assert r.status_code == 200
    rep = r.json()["report"]
    assert "summary" in rep
    assert "molds" in rep
    assert len(rep["bays"]) >= 1
    # 质检乙组未在回样栏签字时，报表不得把这件计入合格待出。
    assert rep["summary"]["pending_hardness_samples"] >= 1
    # 种子中唯一「待检」样对应的工单 RC-251201-02 尚未升正，故只计已签字合格件。
    assert rep["summary"]["buckets"]["release_ready"] == 1


def test_unsigned_hardness_not_counted_released():
    """状态被写脏成合格待出，但回样未签字：报表不得计入合格待出。"""
    from backend.reports_svc import daily_summary
    from tests.rc_f02_fixtures import (
        fresh_db,
        insert_demold_job,
        insert_sample,
    )

    conn, _ = fresh_db()
    job_id = insert_demold_job(conn, job_code="RC-REPORT-UNSIGNED")
    insert_sample(
        conn,
        sample_code="HB-REPORT-UNSIGNED",
        job_id=job_id,
        result="合格",
        operator="cast01",
        resulted=False,
    )
    conn.execute(
        "UPDATE casting_jobs SET status = '合格待出' WHERE id = ?", (job_id,)
    )
    conn.commit()

    summary = daily_summary(conn)
    # 种子中 job 4 是唯一签字齐套的合格待出件；这件未签字不得计入。
    assert summary["buckets"]["release_ready"] == 1
    assert summary["pending_hardness_samples"] >= 1



    from backend.mold_catalog import list_by_series, lookup

    assert lookup("MOLD-A-01") is not None
    assert len(list_by_series("RC-A")) >= 10