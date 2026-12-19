"""embedding / 抽取客户端（httpx MockTransport 单元级模拟）与假向量确定性（§11.4）。"""

from __future__ import annotations

import hashlib
import json
import math

import httpx
import pytest

from knowhub.app.config import Settings
from knowhub.core.errors import AppError
from knowhub.services.embedding import EmbeddingClient
from knowhub.services.extraction_client import ExtractionClient, parse_llm_json


def _settings(**kw) -> Settings:
    base = dict(
        embedding_base_url="http://fake-embedding:8080",
        embedding_model="fake-bge",
        embedding_dimension=8,
        embedding_timeout=2.0,
        extraction_base_url="http://fake-llm:8080",
        extraction_model="fake-extractor",
    )
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def patch_http(monkeypatch):
    """将 httpx.AsyncClient 替换为走 MockTransport 的工厂（单测级模拟，无真实网络）。"""

    def install(handler) -> None:
        real_client = httpx.AsyncClient

        def factory(**kw):
            kw.pop("transport", None)
            return real_client(
                transport=httpx.MockTransport(handler), timeout=kw.get("timeout")
            )

        monkeypatch.setattr(httpx, "AsyncClient", factory)

    return install


class TestEmbeddingClient:
    async def test_not_configured_503(self):
        client = EmbeddingClient(Settings(embedding_base_url=""))
        with pytest.raises(AppError) as err:
            await client.embed(["文本"])
        assert err.value.status_code == 503
        assert err.value.code == "EMBEDDING_NOT_CONFIGURED"

    async def test_unreachable_endpoint_503_after_retry(self, patch_http):
        client = EmbeddingClient(_settings())
        patch_http(lambda request: (_ for _ in ()).throw(httpx.ConnectError("connection refused")))
        with pytest.raises(AppError) as err:
            await client.embed(["文本"])
        assert err.value.code == "EMBEDDING_UNAVAILABLE"
        assert err.value.status_code == 503

    async def test_success_returns_vectors_in_order(self, patch_http):
        settings = _settings()
        client = EmbeddingClient(settings)
        dim = settings.embedding_dimension

        def handler(request: httpx.Request) -> httpx.Response:
            inputs = json.loads(request.content)["input"]
            return httpx.Response(
                200,
                json={"data": [{"index": i, "embedding": [float(i)] * dim} for i in range(len(inputs))]},
            )

        patch_http(handler)
        vectors = await client.embed(["甲", "乙", "丙"])
        assert len(vectors) == 3
        assert vectors[1] == [1.0] * dim

    async def test_dimension_mismatch_is_readable_503(self, patch_http):
        client = EmbeddingClient(_settings())
        patch_http(lambda request: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]}))
        with pytest.raises(AppError) as err:
            await client.embed(["文本"])
        assert err.value.code == "EMBEDDING_UNAVAILABLE"
        assert "维度" in err.value.message


class TestExtractionClient:
    async def test_not_configured_503(self):
        client = ExtractionClient(Settings(extraction_base_url=""))
        with pytest.raises(AppError) as err:
            await client.extract("text", ["Equipment"], [])
        assert err.value.code == "EXTRACTION_NOT_CONFIGURED"

    def test_prompt_contains_whitelist_and_text(self):
        client = ExtractionClient(_settings())
        prompt = client.build_prompt(
            "设备编号:EQ-01 的说明",
            ["Equipment", "Component"],
            [{"name": "has_component", "head_type": "Equipment", "tail_type": "Component"}],
        )
        assert "Equipment" in prompt and "has_component" in prompt and "设备编号:EQ-01" in prompt

    def test_parse_llm_json_tolerates_code_fence(self):
        parsed = parse_llm_json('```json\n{"entities": [], "relations": []}\n```')
        assert parsed == {"entities": [], "relations": []}


class TestFakeVectorDeterminism:
    """compose.test.yaml 假 embedding 的确定性（AC-2 可断言性的根据）。

    与 docker/fake_sidecar.py 同款算法：字符 n-gram（1~3）blake2b 分桶频次 + L2 归一。
    """

    DIM = 256

    def _fake_vector(self, text: str) -> list[float]:
        def bucket(gram: str) -> int:
            return int.from_bytes(
                hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big"
            ) % self.DIM

        vec = [0.0] * self.DIM
        t = text.lower()
        for n in (1, 2, 3):
            for i in range(max(0, len(t) - n + 1)):
                vec[bucket(t[i : i + n])] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec]

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b))

    def test_substring_query_ranks_containing_chunk_higher(self):
        chunk_with = "每日巡检规范：检查轴承温度并记录排气压力，超限停机。" * 10
        chunk_without = "培训材料：安全注意事项与逃生路线示意。" * 10
        qv = self._fake_vector("轴承温度")
        sim_with = self._cosine(qv, self._fake_vector(chunk_with))
        sim_without = self._cosine(qv, self._fake_vector(chunk_without))
        assert sim_with > sim_without
        assert sim_with > 0.1

    def test_deterministic_across_runs(self):
        assert self._fake_vector("确定性检查") == self._fake_vector("确定性检查")
