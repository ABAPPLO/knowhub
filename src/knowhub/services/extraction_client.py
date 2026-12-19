"""抽取 LLM 客户端：OpenAI 兼容 /v1/chat/completions + JSON 输出提示词（D-抽取实现）。

未配置 → EXTRACTION_NOT_CONFIGURED（503）；不可达/解析失败 → EXTRACTION_UNAVAILABLE。
"""

from __future__ import annotations

import json
import logging
import re

import httpx

from ..app.config import Settings
from ..core.errors import AppError

logger = logging.getLogger("knowhub.extraction")

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_llm_json(content: str) -> dict:
    """LLM 输出宽容解析：剥离 markdown 代码围栏后按 JSON 解析。"""
    cleaned = _CODE_FENCE_RE.sub("", content.strip())
    return json.loads(cleaned)


class ExtractionClient:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    @property
    def configured(self) -> bool:
        return self._s.extraction_configured

    def build_prompt(self, chunk_text: str, entity_types: list[str], relation_types: list[dict]) -> str:
        rel_lines = "\n".join(
            f"- {r['name']}: {r['head_type']} → {r['tail_type']}" for r in relation_types
        )
        return (
            "你是制造领域的知识抽取引擎。请从下面的文本中抽取实体与关系候选，"
            "严格只使用本体允许的类型，输出 JSON（不要输出其他内容）：\n"
            '{"entities": [{"type": "...", "name": "...", "attributes": {...}}],\n'
            ' "relations": [{"relation_type": "...", "head": {"type": "...", "name": "..."}, '
            '"tail": {"type": "...", "name": "..."}}]}\n\n'
            "允许的实体类型：\n" + "\n".join(f"- {t}" for t in entity_types) + "\n\n"
            "允许的关系类型（头类型 → 尾类型）：\n" + (rel_lines or "（无）") + "\n\n"
            "文本：\n" + chunk_text
        )

    async def extract(self, chunk_text: str, entity_types: list[str], relation_types: list[dict]) -> dict:
        if not self.configured:
            raise AppError(
                status_code=503,
                code="EXTRACTION_NOT_CONFIGURED",
                message="抽取 LLM 端点未配置（EXTRACTION_BASE_URL / EXTRACTION_MODEL），无法触发抽取",
            )
        headers = {"Content-Type": "application/json"}
        if self._s.extraction_api_key:
            headers["Authorization"] = f"Bearer {self._s.extraction_api_key}"
        payload = {
            "model": self._s.extraction_model,
            "messages": [
                {
                    "role": "user",
                    "content": self.build_prompt(chunk_text, entity_types, relation_types),
                }
            ],
            "temperature": 0,
        }
        url = self._s.extraction_base_url.rstrip("/") + "/v1/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self._s.extraction_timeout) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise AppError(
                status_code=503,
                code="EXTRACTION_UNAVAILABLE",
                message=f"抽取 LLM 端点不可达：{exc}",
            ) from exc
        if resp.status_code >= 400:
            raise AppError(
                status_code=503,
                code="EXTRACTION_UNAVAILABLE",
                message=f"抽取 LLM 端点返回 {resp.status_code}：{resp.text[:200]}",
            )
        content = resp.json()["choices"][0]["message"]["content"]
        try:
            return parse_llm_json(content)
        except (ValueError, KeyError) as exc:
            raise AppError(
                status_code=503,
                code="EXTRACTION_UNAVAILABLE",
                message=f"抽取 LLM 输出无法解析为 JSON：{exc}",
            ) from exc
