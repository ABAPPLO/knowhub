"""全部配置经环境变量注入（NFR-D3 唯一配置面，design.md §11.2）。"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    # --- 基础 ---
    knowhub_port: int = 8000
    knowhub_database_url: str = "postgresql+asyncpg://knowhub:knowhub@localhost:5432/knowhub"
    knowhub_files_dir: str = "/data/files"
    knowhub_log_level: str = "INFO"
    # bootstrap admin Key：启动期无任何 active admin Key 时自动创建（一次性，随后可吊销轮换）
    knowhub_admin_api_key: str = ""

    # --- embedding 端点（OpenAI 兼容 /v1/embeddings）；空 = 能力未配置（NFR-D2）---
    embedding_base_url: str = ""
    embedding_model: str = "bge-large-zh-v1.5"
    embedding_dimension: int = 1024
    embedding_api_key: str = ""
    embedding_timeout: float = 30.0

    # --- 抽取 LLM 端点（OpenAI 兼容 /v1/chat/completions）；空 = 能力未配置 ---
    extraction_base_url: str = ""
    extraction_model: str = ""
    extraction_api_key: str = ""
    extraction_timeout: float = 120.0

    # --- P2 开关（默认关，关闭时退化为纯向量且结果正确）---
    hybrid_search_enabled: bool = False
    rerank_base_url: str = ""

    # --- 调优 ---
    knowhub_hnsw_ef_search: int = 200
    knowhub_embed_batch_size: int = 32
    knowhub_embed_concurrency: int = 8
    knowhub_parse_timeout: int = 120  # 单文件解析超时（NFR-S3）

    @property
    def embedding_configured(self) -> bool:
        return bool(self.embedding_base_url.strip())

    @property
    def extraction_configured(self) -> bool:
        return bool(self.extraction_base_url.strip() and self.extraction_model.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
