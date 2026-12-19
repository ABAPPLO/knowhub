"""D-ID 前缀 / 分页 / 统一错误结构 / 日志脱敏（NFR-M1）。"""

from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from knowhub.core.errors import AppError, register_error_handlers
from knowhub.core.ids import PREFIXES, new_id
from knowhub.core.logging import redact
from knowhub.core.pagination import PageParams


class TestIds:
    @pytest.mark.parametrize("kind,Prefix", [(k, v) for k, v in PREFIXES.items()])
    def test_format(self, kind, Prefix):
        value = new_id(kind)
        assert value.startswith(Prefix)
        assert re.fullmatch(rf"{re.escape(Prefix)}[0-9a-f]{{32}}", value)

    def test_uniqueness(self):
        ids = {new_id("document") for _ in range(1000)}
        assert len(ids) == 1000


class TestPagination:
    def test_offset(self):
        assert PageParams(page=1, size=20).offset == 0
        assert PageParams(page=3, size=50).offset == 100


class TestErrorStructure:
    def _app(self) -> FastAPI:
        app = FastAPI()
        register_error_handlers(app)

        @app.get("/boom")
        async def boom():
            raise AppError(status_code=409, code="ONTOLOGY_TYPE_IN_USE", message="被引用",
                           details={"referenced_by": {"count": 1}})

        @app.get("/validate")
        async def validate(q: int):
            return {"q": q}

        @app.get("/unhandled")
        async def unhandled():
            raise RuntimeError("secret detail 不应外泄")

        return app

    def test_app_error_unified_structure(self):
        with TestClient(self._app()) as client:
            resp = client.get("/boom")
            assert resp.status_code == 409
            body = resp.json()
            assert body["code"] == "ONTOLOGY_TYPE_IN_USE"
            assert body["message"] == "被引用"
            assert "request_id" in body
            assert body["details"]["referenced_by"]["count"] == 1

    def test_validation_error_422(self):
        with TestClient(self._app()) as client:
            resp = client.get("/validate?q=abc")
            assert resp.status_code == 422
            assert resp.json()["code"] == "VALIDATION_ERROR"
            assert resp.json()["details"]["violations"]

    def test_unhandled_error_sanitized(self):
        with TestClient(self._app(), raise_server_exceptions=False) as client:
            resp = client.get("/unhandled")
            assert resp.status_code == 500
            assert resp.json()["code"] == "INTERNAL_ERROR"
            assert "secret" not in resp.text


class TestRedaction:
    def test_db_url_password_redacted(self):
        url = "postgresql+asyncpg://knowhub:s3cret@postgres:5432/knowhub"
        assert "s3cret" not in redact(url)
        assert "knowhub:***@postgres" in redact(url)

    def test_key_assignment_redacted(self):
        assert "abc123" not in redact("api_key=abc123&x=1")
        redacted = redact("Authorization=token123")
        assert "token123" not in redacted
        assert "***" in redacted
