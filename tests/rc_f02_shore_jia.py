"""rc_f02 · 甲写法：脱模合格章与硬度回样结果纳入同一数据库事务。

复现单 resincast-02：工单 RC-251201-02 处于「待脱模」、样号 HB-251201-02 仍是「待检」，
而冷铸件侧壁却已出现合格章 —— 现状 `qa.stamp_release` 在样袋未回时也把正式合格章
写进 `release_stamps.hardness_stamp`，且门户鉴权允许冷铸甲班（operator）代盖质检章。

先见红，再改实现。主链路：回样齐套才盖章；样未回则整单打回，正式合格章栏零改。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.casting import jobs as job_svc
from backend.qa import hardness as qa
from backend.rules import RuleError
from tests.rc_f02_fixtures import (
    fresh_db,
    insert_demold_job,
    insert_sample,
    job_by_code,
    sample_by_code,
    stamps_for,
)

# rc_app 由 tests/conftest.py 提供（自动发现的 fixture）。


def _login(client: TestClient, user: str, password: str) -> dict[str, str]:
    r = client.post("/api/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}


# ------------------------------------------------------------------ 硬质检服务


def test_seed_pending_sample_cannot_take_formal_stamp():
    """复现单原样：待脱模 + 样待检，正式合格章栏必须零改。"""
    conn, _ = fresh_db()
    job = job_by_code(conn, "RC-251201-02")
    sample = sample_by_code(conn, "HB-251201-02")
    assert job["status"] == "待脱模"
    assert sample["result"] == "待检"
    assert sample["resulted_at"] == ""

    with pytest.raises(RuleError) as exc:
        qa.stamp_release(conn, job["id"], vacuum=True, hardness=True, operator="qa02")
    assert "硬度" in str(exc.value) or "回样" in str(exc.value)

    stamp = stamps_for(conn, job["id"])
    assert stamp is None or (
        int(stamp["hardness_stamp"]) == 0 and stamp["stamped_at"] == ""
    )
    assert job_svc.get_job(conn, job["id"])["status"] == "待脱模"


def test_partial_hardness_stamp_also_blocked_while_sample_pending():
    """样未回时，只请求硬度单戳同样不得落章。"""
    conn, _ = fresh_db()
    job = job_by_code(conn, "RC-251201-02")
    with pytest.raises(RuleError):
        qa.stamp_release(conn, job["id"], vacuum=False, hardness=True, operator="qa02")
    stamp = stamps_for(conn, job["id"])
    assert stamp is None or int(stamp["hardness_stamp"]) == 0


def test_unsigned_sample_blocks_formal_stamp():
    """回样有读数但质检乙组未在回样栏签字（resulted_at 空），不得盖章。"""
    conn, _ = fresh_db()
    job_id = insert_demold_job(conn, job_code="RC-F02-UNSIGNED")
    insert_sample(
        conn,
        sample_code="HB-F02-UNSIGNED",
        job_id=job_id,
        result="合格",
        operator="cast01",
        resulted=False,
    )
    with pytest.raises(RuleError):
        qa.stamp_release(conn, job_id, vacuum=True, hardness=True, operator="qa02")
    stamp = stamps_for(conn, job_id)
    assert stamp is None or int(stamp["hardness_stamp"]) == 0


def test_atomic_release_writes_both_stamps_and_status_in_one_txn():
    """甲：回样齐套并签字后，原子升正——双戳与放行状态在同一事务内落账。"""
    conn, _ = fresh_db()
    job_id = insert_demold_job(conn, job_code="RC-F02-ATOMIC")
    insert_sample(
        conn,
        sample_code="HB-F02-ATOMIC",
        job_id=job_id,
        result="合格",
        operator="qa02",
        resulted=True,
    )

    job = qa.try_mark_release(conn, job_id, "qa02")
    assert job["status"] == "合格待出"

    stamp = stamps_for(conn, job_id)
    assert stamp is not None
    assert int(stamp["vacuum_stamp"]) == 1
    assert int(stamp["hardness_stamp"]) == 1
    assert stamp["stamped_at"]
    assert stamp["operator"] == "qa02"


def test_unsigned_sample_blocks_atomic_release():
    """签字未完成时整单打回，状态与戳记零改。"""
    conn, _ = fresh_db()
    job_id = insert_demold_job(conn, job_code="RC-F02-ATOMIC-UNSIGNED")
    insert_sample(
        conn,
        sample_code="HB-F02-ATOMIC-UNSIGNED",
        job_id=job_id,
        result="合格",
        operator="cast01",
        resulted=False,
    )
    with pytest.raises(RuleError):
        qa.try_mark_release(conn, job_id, "qa02")
    assert job_svc.get_job(conn, job_id)["status"] == "待脱模"
    assert stamps_for(conn, job_id) is None


def test_demold_job_without_any_sample_cannot_release():
    conn, _ = fresh_db()
    job_id = insert_demold_job(conn, job_code="RC-F02-NO-SAMPLE")
    with pytest.raises(RuleError):
        qa.try_mark_release(conn, job_id, "qa02")
    assert job_svc.get_job(conn, job_id)["status"] == "待脱模"


# ------------------------------------------------------------------ 门户鉴权


def test_cast01_cannot_stand_in_for_qa_release(rc_app: TestClient):
    """冷铸甲班（operator）不得代盖质检合格章。"""
    h = _login(rc_app, "cast01", "cast01")
    r = rc_app.post("/api/qa/release/2", headers=h)
    assert r.status_code in (401, 403), r.text


def test_cast01_cannot_write_qa_sample_result(rc_app: TestClient):
    h = _login(rc_app, "cast01", "cast01")
    r = rc_app.post(
        "/api/qa/samples/result",
        headers=h,
        json={"sample_id": 1, "shored_hb": 80.0, "passed": True},
    )
    assert r.status_code in (401, 403), r.text


def test_qa02_can_release_after_signed_result(rc_app: TestClient):
    """质检乙组签字回样后，原子升正并落正式双戳。"""
    h = _login(rc_app, "qa02", "qa-demo")

    r0 = rc_app.post(
        "/api/qa/samples/result",
        headers=h,
        json={"sample_id": 1, "shored_hb": 80.0, "passed": True},
    )
    assert r0.status_code == 200, r0.text
    item = r0.json()["item"]
    assert item["result"] == "合格"
    assert item["resulted_at"]
    assert item["operator"] == "qa02"

    r1 = rc_app.post("/api/qa/release/2", headers=h)
    assert r1.status_code == 200, r1.text
    job = r1.json()["job"]
    assert job["status"] == "合格待出"

    from backend.main import conn as app_conn

    st = stamps_for(app_conn(), 2)
    assert st is not None
    assert int(st["vacuum_stamp"]) == 1
    assert int(st["hardness_stamp"]) == 1
    assert st["stamped_at"]


def test_qa02_pending_sample_still_blocked(rc_app: TestClient):
    """质检签字前（样仍待检）即便质检本人也不能盖章升正。"""
    h = _login(rc_app, "qa02", "qa-demo")
    r = rc_app.post("/api/qa/release/2", headers=h)
    assert r.status_code == 400
    assert "硬度" in r.json()["error"] or "回样" in r.json()["error"]
