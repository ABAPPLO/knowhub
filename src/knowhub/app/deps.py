"""依赖注入：容器（adapters + services 装配）、DB 会话、X-API-Key 鉴权、分页。

NFR-M2：业务层依赖只在此处与 adapters 实现绑定；替换向量/图存储 = 换实现类 + 配置。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Callable

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ..adapters.graph.base import GraphStore
from ..adapters.graph.pg_adjacency import PgAdjacencyStore
from ..adapters.relational.repos import (
    ApiKeysRepo,
    CandidatesRepo,
    ChunksRepo,
    DocumentsRepo,
    IdempotencyRepo,
    OntologyRepo,
    ProcessesRepo,
    TasksRepo,
)
from ..adapters.vector.base import VectorStore
from ..adapters.vector.pgvector_store import PgvectorStore
from ..core.errors import AppError
from ..core.ids import new_request_id
from ..core.pagination import PageParams, page_params
from ..services.auth import AuthService, Principal, role_at_least
from ..services.documents import DocumentsService
from ..services.embedding import EmbeddingClient
from ..services.extraction import ExtractionService
from ..services.extraction_client import ExtractionClient
from ..services.graph import GraphService
from ..services.idempotency import IdempotencyService
from ..services.ontology import OntologyService
from ..services.processes import ProcessesService
from ..services.search import SearchService
from .config import Settings


@dataclass
class Container:
    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    # adapters
    vector_store: VectorStore
    graph_store: GraphStore
    # clients
    embedding_client: EmbeddingClient
    extraction_client: ExtractionClient
    # services
    auth: AuthService
    documents: DocumentsService
    ontology: OntologyService
    graph: GraphService
    extraction: ExtractionService
    processes: ProcessesService
    search: SearchService
    idempotency: IdempotencyService
    # repos（薄路由直接用）
    docs_repo: DocumentsRepo
    chunks_repo: ChunksRepo
    tasks_repo: TasksRepo
    candidates_repo: CandidatesRepo
    keys_repo: ApiKeysRepo
    idem_repo: IdempotencyRepo


def create_container(settings: Settings, engine) -> Container:
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    vector_store = PgvectorStore(ef_search=settings.knowhub_hnsw_ef_search)
    graph_store = PgAdjacencyStore()
    embedding_client = EmbeddingClient(settings)
    extraction_client = ExtractionClient(settings)
    docs_repo, chunks_repo = DocumentsRepo(), ChunksRepo()
    tasks_repo, candidates_repo = TasksRepo(), CandidatesRepo()
    keys_repo, idem_repo = ApiKeysRepo(), IdempotencyRepo()
    ontology_repo = OntologyRepo()
    auth = AuthService(keys_repo)
    graph = GraphService(graph_store, ontology_repo, vector_store, embedding_client)
    return Container(
        settings=settings,
        session_factory=session_factory,
        vector_store=vector_store,
        graph_store=graph_store,
        embedding_client=embedding_client,
        extraction_client=extraction_client,
        auth=auth,
        documents=DocumentsService(docs_repo, chunks_repo, tasks_repo, settings),
        ontology=OntologyService(ontology_repo),
        graph=graph,
        extraction=ExtractionService(docs_repo, tasks_repo, candidates_repo, extraction_client, graph),
        processes=ProcessesService(ProcessesRepo(), docs_repo, graph_store),
        search=SearchService(vector_store, embedding_client, settings),
        idempotency=IdempotencyService(idem_repo),
        docs_repo=docs_repo,
        chunks_repo=chunks_repo,
        tasks_repo=tasks_repo,
        candidates_repo=candidates_repo,
        keys_repo=keys_repo,
        idem_repo=idem_repo,
    )


def get_container(request: Request) -> Container:
    return request.app.state.container


async def get_session(
    container: Annotated[Container, Depends(get_container)],
) -> AsyncSession:
    """请求级会话：成功提交、异常回滚。"""
    async with container.session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


SessionDep = Annotated[AsyncSession, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]
PageDep = Annotated[PageParams, Depends(page_params)]


# ---------------- 鉴权（D-鉴权：X-API-Key + SHA-256 哈希点查）----------------
def _authenticator(required_role: str) -> Callable:
    async def _dependency(
        request: Request,
        session: SessionDep,
        container: ContainerDep,
    ) -> Principal:
        principal = await container.auth.authenticate(session, request.headers.get("X-API-Key"))
        if not role_at_least(principal.role, required_role):
            raise AppError(
                403,
                "AUTH_FORBIDDEN",
                f"角色权限不足（需要 {required_role}，当前 {principal.role}）",
            )
        return principal

    return _dependency


require_reader = _authenticator("reader")
require_curator = _authenticator("curator")
require_admin = _authenticator("admin")

ReaderDep = Annotated[Principal, Depends(require_reader)]
CuratorDep = Annotated[Principal, Depends(require_curator)]
AdminDep = Annotated[Principal, Depends(require_admin)]

__all__ = [
    "Container",
    "create_container",
    "get_container",
    "get_session",
    "SessionDep",
    "ContainerDep",
    "PageDep",
    "ReaderDep",
    "CuratorDep",
    "AdminDep",
    "new_request_id",
]
