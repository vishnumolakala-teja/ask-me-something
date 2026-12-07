"""Initial persisted RAG schema."""

from alembic import op

revision = "0001"
down_revision = None

DDL = (
    "CREATE EXTENSION IF NOT EXISTS vector",
    """CREATE TABLE users (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text UNIQUE NOT NULL,
        password_hash text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE knowledge_bases (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES users
        ON DELETE CASCADE, name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(owner_id, name))""",
    """CREATE TABLE documents (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), kb_id uuid NOT NULL REFERENCES
        knowledge_bases ON DELETE CASCADE, filename text NOT NULL, file_type text NOT NULL,
        version integer NOT NULL CHECK(version > 0), content_hash text NOT NULL,
        content bytea NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        indexed_at timestamptz, UNIQUE(kb_id, filename, version), UNIQUE(kb_id, content_hash))""",
    """CREATE TABLE chunks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), document_id uuid NOT NULL REFERENCES
        documents ON DELETE CASCADE, ordinal integer NOT NULL, body text NOT NULL,
        page integer, heading text, search tsvector GENERATED ALWAYS AS
        (to_tsvector('english', body)) STORED, UNIQUE(document_id, ordinal))""",
    """CREATE TABLE embeddings (
        chunk_id uuid PRIMARY KEY REFERENCES chunks ON DELETE CASCADE, model text NOT NULL,
        embedding vector(384) NOT NULL)""",
    "CREATE INDEX chunks_search_idx ON chunks USING gin(search)",
    "CREATE INDEX embeddings_model_idx ON embeddings(model)",
    """CREATE TABLE ingestion_jobs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), document_id uuid NOT NULL REFERENCES
        documents ON DELETE CASCADE, status text NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','complete','failed')), attempts integer NOT NULL
        DEFAULT 0, available_at timestamptz NOT NULL DEFAULT now(), lease_until timestamptz,
        lease_id uuid, error text, options jsonb NOT NULL, created_at timestamptz DEFAULT now())""",
    """CREATE UNIQUE INDEX jobs_active_idx ON ingestion_jobs(document_id)
        WHERE status IN ('queued','running')""",
    "CREATE INDEX jobs_queue_idx ON ingestion_jobs(status, available_at)",
    """CREATE TABLE conversations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), kb_id uuid NOT NULL REFERENCES
        knowledge_bases ON DELETE CASCADE, title text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""",
    "CREATE INDEX conversations_kb_idx ON conversations(kb_id, created_at DESC)",
    """CREATE TABLE messages (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), conversation_id uuid NOT NULL REFERENCES
        conversations ON DELETE CASCADE, question text NOT NULL, answer text NOT NULL,
        citations jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""",
    "CREATE INDEX messages_conversation_idx ON messages(conversation_id, created_at)",
    """CREATE TABLE feedback (
        message_id uuid PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
        rating integer NOT NULL CHECK(rating IN (-1,1)))""",
    """CREATE TABLE audit_logs (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, owner_id uuid REFERENCES users
        ON DELETE CASCADE, action text NOT NULL, target uuid,
        created_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE usage_metrics (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, owner_id uuid REFERENCES users
        ON DELETE CASCADE, model text NOT NULL, input_tokens integer NOT NULL,
        output_tokens integer NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""",
    "CREATE INDEX usage_owner_idx ON usage_metrics(owner_id, created_at)",
)


def upgrade():
    for statement in DDL:
        op.execute(statement)


def downgrade():
    op.execute(
        "DROP TABLE usage_metrics, audit_logs, feedback, messages, conversations, "
        "ingestion_jobs, embeddings, chunks, documents, knowledge_bases, users"
    )
