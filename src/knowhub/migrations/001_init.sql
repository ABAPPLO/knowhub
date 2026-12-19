-- knowhub 初始 schema（幂等）：关系数据 + 向量 + 图邻接 + 任务队列，单 PostgreSQL 承载（D-存储）
-- 向量维度由 KNOWHUB 环境变量 EMBEDDING_DIMENSION 在迁移期固化（design.md §11.3，RS-7）。

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ---------- 文档域 ----------
CREATE TABLE IF NOT EXISTS documents (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    department     TEXT,
    tags           TEXT[] NOT NULL DEFAULT '{}',
    business_type  TEXT,
    source_filename TEXT NOT NULL,
    mime_type      TEXT,
    file_path      TEXT NOT NULL,
    byte_size      BIGINT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    warning        TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents (status);
CREATE INDEX IF NOT EXISTS idx_documents_department ON documents (department);
CREATE INDEX IF NOT EXISTS idx_documents_tags ON documents USING gin (tags);

CREATE TABLE IF NOT EXISTS chunks (
    id           TEXT PRIMARY KEY,
    document_id  TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    seq          INT NOT NULL,
    text         TEXT NOT NULL,
    char_start   INT NOT NULL,
    char_end     INT NOT NULL,
    page         INT,
    section_path TEXT,
    embedding    vector({{EMBEDDING_DIMENSION}}),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks (document_id, seq);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_text_trgm ON chunks USING gin (text gin_trgm_ops);

-- ---------- 任务域 ----------
CREATE TABLE IF NOT EXISTS tasks (
    id           TEXT PRIMARY KEY,
    type         TEXT NOT NULL,
    document_id  TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'pending',
    attempts     INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 3,
    error        TEXT,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at   TIMESTAMPTZ,
    finished_at  TIMESTAMPTZ,
    duration_ms  INT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);
CREATE INDEX IF NOT EXISTS idx_tasks_type ON tasks (type);
CREATE INDEX IF NOT EXISTS idx_tasks_document ON tasks (document_id);

CREATE TABLE IF NOT EXISTS extraction_candidates (
    id             TEXT PRIMARY KEY,
    task_id        TEXT NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
    kind           TEXT NOT NULL,
    entity_type    TEXT,
    name           TEXT,
    attributes     JSONB NOT NULL DEFAULT '{}',
    relation_type  TEXT,
    head_ref       JSONB,
    tail_ref       JSONB,
    source         JSONB NOT NULL DEFAULT '{}',
    status         TEXT NOT NULL DEFAULT 'pending',
    result_id      TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_candidates_task ON extraction_candidates (task_id);
CREATE INDEX IF NOT EXISTS idx_candidates_status ON extraction_candidates (status);

-- ---------- 本体域 ----------
CREATE TABLE IF NOT EXISTS ontology_entity_types (
    name         TEXT PRIMARY KEY,
    display_name TEXT,
    attributes   JSONB NOT NULL DEFAULT '[]',
    builtin      BOOLEAN NOT NULL DEFAULT false,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ontology_relation_types (
    name         TEXT PRIMARY KEY,
    display_name TEXT,
    head_type    TEXT NOT NULL REFERENCES ontology_entity_types (name),
    tail_type    TEXT NOT NULL REFERENCES ontology_entity_types (name),
    builtin      BOOLEAN NOT NULL DEFAULT false,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------- 图谱域（邻接表）----------
CREATE TABLE IF NOT EXISTS graph_entities (
    id             TEXT PRIMARY KEY,
    type           TEXT NOT NULL REFERENCES ontology_entity_types (name),
    name           TEXT NOT NULL,
    aliases        TEXT[] NOT NULL DEFAULT '{}',
    attributes     JSONB NOT NULL DEFAULT '{}',
    source_refs    JSONB NOT NULL DEFAULT '[]',
    name_embedding vector({{EMBEDDING_DIMENSION}}),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (type, name)
);
CREATE INDEX IF NOT EXISTS idx_entities_type ON graph_entities (type);
CREATE INDEX IF NOT EXISTS idx_entities_name_trgm ON graph_entities USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_entities_name_embedding_hnsw ON graph_entities USING hnsw (name_embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS graph_relations (
    id             TEXT PRIMARY KEY,
    relation_type  TEXT NOT NULL REFERENCES ontology_relation_types (name),
    head_entity_id TEXT NOT NULL REFERENCES graph_entities (id) ON DELETE CASCADE,
    tail_entity_id TEXT NOT NULL REFERENCES graph_entities (id) ON DELETE CASCADE,
    attributes     JSONB NOT NULL DEFAULT '{}',
    source_refs    JSONB NOT NULL DEFAULT '[]',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (relation_type, head_entity_id, tail_entity_id)
);
CREATE INDEX IF NOT EXISTS idx_relations_head ON graph_relations (head_entity_id);
CREATE INDEX IF NOT EXISTS idx_relations_tail ON graph_relations (tail_entity_id);
CREATE INDEX IF NOT EXISTS idx_relations_head_type ON graph_relations (head_entity_id, relation_type);
CREATE INDEX IF NOT EXISTS idx_relations_tail_type ON graph_relations (tail_entity_id, relation_type);

-- ---------- 流程域 ----------
CREATE TABLE IF NOT EXISTS processes (
    id          TEXT PRIMARY KEY,
    code        TEXT NOT NULL,
    name        TEXT NOT NULL,
    version     INT NOT NULL,
    description TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (code, version)
);

CREATE TABLE IF NOT EXISTS process_steps (
    id           TEXT PRIMARY KEY,
    process_id   TEXT NOT NULL REFERENCES processes (id) ON DELETE CASCADE,
    seq          INT NOT NULL,
    name         TEXT NOT NULL,
    description  TEXT,
    params       JSONB NOT NULL DEFAULT '{}',
    document_ids TEXT[] NOT NULL DEFAULT '{}',
    entity_ids   TEXT[] NOT NULL DEFAULT '{}',
    UNIQUE (process_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_steps_process ON process_steps (process_id, seq);

-- ---------- 鉴权与幂等 ----------
CREATE TABLE IF NOT EXISTS api_keys (
    id           TEXT PRIMARY KEY,
    prefix       TEXT NOT NULL,
    key_hash     TEXT NOT NULL UNIQUE,
    role         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'active',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at   TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key                 TEXT PRIMARY KEY,
    endpoint            TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    response            JSONB NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_idempotency_created ON idempotency_keys (created_at);
