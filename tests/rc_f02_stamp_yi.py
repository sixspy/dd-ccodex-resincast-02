"""rc_f02 · 乙写法未混入守卫（甲已落地）。

主链路只准落地一条。本题选甲：同一个数据库事务内「回样齐套 → 双戳 → 升正」，
样未回整单打回、正式合格章栏零改。本文件不实现乙的影子章稿匣，而是断言乙机制
没有被悄悄混入，同时保留乙原要防的对账失败面：工单页与硬度页对账时，未回样不得
被误当成已合格。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.casting import jobs as job_svc
from backend.config import JOB_STATUS_RELEASE
from backend.qa import hardness as qa
from backend.rules import RuleError
from tests.rc_f02_fixtures import (
    ensure_qa_user,
    fresh_db,
    insert_demold_job,
    insert_sample,
    job_by_code,
    sample_by_code,
    stamps_for,
)


def _login(client: TestClient, user: str, password: str) -> dict[str, str]:
    r = client.post("/api/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}


# ------------------------------------------------------------ 乙机制未混入


def test_no_shadow_draft_table():
    """甲已落地：schema 中不得出现乙的 stamp_drafts 影子稿匣表。"""
    conn, path = fresh_db()
    names = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert "stamp_drafts" not in names, f"乙机制混入：{sorted(names)}"
    conn.close()


def test_no_shadow_stamp_api(rc_app: TestClient):
    """不得存在影子盖章接口（乙的 stage/promote 路由）。"""
    h = _login(rc_app, "qa02", "qa-demo")
    r = rc_app.post("/api/qa/shadow/2", headers=h)
    assert r.status_code in (404, 405), r.text


def test_no_shadow_module_symbols():
    """硬度服务不得暴露乙的 stage/promote 函数。"""
    for name in ("stage_shadow_stamp", "promote_shadow_stamp", "release_state"):
        assert not hasattr(qa, name), f"乙机制混入：qa.{name}"


# ------------------------------------------------------------ 原乙失败面保留


def test_pending_sample_never_reads_as_qualified():
    """对账失败测乙：待检样不能被工单页 / 硬度页当成已合格。"""
    conn, _ = fresh_db()
    job = job_by_code(conn, "RC-251201-02")
    sample = sample_by_code(conn, "HB-251201-02")
    assert sample["result"] == "待检"

    # 有人试图先落正式章：必须被打回，正式栏零改。
    try:
        qa.stamp_release(conn, job["id"], vacuum=True, hardness=True, operator="qa02")
    except RuleError:
        pass

    stamp = stamps_for(conn, job["id"])
    assert stamp is None or int(stamp["hardness_stamp"]) == 0
    assert job_svc.get_job(conn, job["id"])["status"] == "待脱模"


def test_release_page_matches_hardness_page_while_pending(rc_app: TestClient):
    h = _login(rc_app, "cast01", "cast01")
    jobs = rc_app.get("/api/jobs", headers=h).json()["items"]
    row = next(j for j in jobs if j["job_code"] == "RC-251201-02")
    assert row["status"] == "待脱模"

    samples = rc_app.get("/api/qa/samples?job_id=2", headers=h).json()["items"]
    assert [s["result"] for s in samples] == ["待检"]
    # 硬度页读到的正式合格章栏：零。
    assert all(s["formal_hardness_stamp"] in (0, None) for s in samples)


def test_metric_does_not_count_pending_as_released(rc_app: TestClient):
    """指标台：回样空着时合格数不得上涨。"""
    h = _login(rc_app, "cast01", "cast01")
    before = rc_app.get("/api/metrics/summary", headers=h).json()["tiles"]["合格待出"]
    hq = _login(rc_app, "qa02", "qa-demo")
    # 样未回直接请求升正 → 打回，合格数不动。
    r = rc_app.post("/api/qa/release/2", headers=hq)
    assert r.status_code == 400
    after = rc_app.get("/api/metrics/summary", headers=h).json()["tiles"]["合格待出"]
    assert after == before


# ------------------------------------------------------------ 甲路径直通（无稿匣）


def test_alpha_path_needs_no_draft_staging():
    """甲不需要影子稿匣：回样齐套后可直接原子升正。"""
    conn, _ = fresh_db()
    ensure_qa_user(conn, "qa04")
    job_id = insert_demold_job(conn, job_code="RC-F02-NO-DRAFT")
    insert_sample(
        conn,
        sample_code="HB-F02-NO-DRAFT",
        job_id=job_id,
        result="合格",
        operator="qa02",
        resulted=True,
    )
    job = qa.try_mark_release(conn, job_id, "qa02")
    assert job["status"] == JOB_STATUS_RELEASE
    stamp = stamps_for(conn, job_id)
    assert stamp is not None
    assert int(stamp["vacuum_stamp"]) == 1
    assert int(stamp["hardness_stamp"]) == 1
