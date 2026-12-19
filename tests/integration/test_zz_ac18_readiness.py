"""AC-18：停掉依赖存储（PostgreSQL）→ readiness 503；恢复 → 自动回 200。

本地自举形态专用（可直控 PG 进程；文件名 zz 保证最后执行，避免影响其他用例）。
compose 形态（KNOWHUB_TEST_BASE_URL）下 SKIP 并说明替代路径。
"""

from __future__ import annotations

import os
import subprocess
import time

import httpx
import pytest

from conftest import BASE_URL_ENV

PG_BIN = "/tmp/pgroot/usr/lib/postgresql/16/bin"
PG_ENV = {
    "LD_LIBRARY_PATH": "/tmp/pgroot/usr/lib/x86_64-linux-gnu",
    "LD_PRELOAD": "/tmp/fakeuid.so",
}


def _pg(*args: str) -> None:
    subprocess.run([f"{PG_BIN}/pg_ctl", "-D", "/tmp/pgdata", *args],
                   env={**os.environ, **PG_ENV}, check=True, capture_output=True)


def _start_args() -> list[str]:
    return ["-o", "-p 5433 -k /tmp/pgsock -h 127.0.0.1", "-l", "/tmp/pgdata/server.log", "start"]


@pytest.mark.integration
class TestAc18Readiness:
    def test_dependency_down_then_up(self, client):
        if os.environ.get(BASE_URL_ENV):
            pytest.skip("compose 形态下由运维流程/docker compose stop postgres 验证（见 docs/deployment.md）")
        if not os.path.exists(f"{PG_BIN}/pg_ctl"):
            pytest.skip("本地 PG 控制工具不可用")

        # 基线：就绪
        assert client.get("/readyz").status_code == 200

        # 停 PG → readiness 503
        _pg("stop", "-m", "fast")
        deadline = time.time() + 30
        code = None
        while time.time() < deadline:
            try:
                code = client.get("/readyz", timeout=5).status_code
            except httpx.HTTPError:
                code = None
            if code == 503:
                break
            time.sleep(0.5)
        assert code == 503, f"依赖不可达时 readyz 应 503，实际 {code}"
        # 健康检查（liveness）不受影响
        assert client.get("/healthz").status_code == 200

        # 起 PG → 自动回 200
        _pg(*_start_args())
        deadline = time.time() + 60
        code = None
        while time.time() < deadline:
            try:
                code = client.get("/readyz", timeout=5).status_code
            except httpx.HTTPError:
                code = None
            if code == 200:
                break
            time.sleep(1.0)
        assert code == 200, "依赖恢复后 readyz 应回 200"
