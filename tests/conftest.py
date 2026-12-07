"""rc_f02 测试公共夹具：每例独立库 + 独立应用连接。"""
from __future__ import annotations

import pytest


@pytest.fixture()
def rc_app(tmp_path, monkeypatch):
    """独立临时库的 TestClient，避免与母仓冒烟共享全局连接。"""
    db = tmp_path / "rc_f02_api.sqlite3"
    monkeypatch.setenv("RESINCAST_DB", str(db))

    import backend.main as main
    from backend.portal import auth

    if main._conn is not None:
        main._conn.close()
    main._conn = None
    auth._SESSIONS.clear()

    from fastapi.testclient import TestClient

    with TestClient(main.app) as c:
        yield c

    if main._conn is not None:
        main._conn.close()
    main._conn = None
    auth._SESSIONS.clear()
