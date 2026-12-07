"""Erase stored answers and excerpts when their source chunks are removed."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute(
        "CREATE INDEX messages_citations_idx ON messages USING gin (citations jsonb_path_ops)"
    )
    op.execute("""
        CREATE FUNCTION redact_chunk_citations() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE messages SET citations='[]'::jsonb,
                answer='A cited source was deleted or reindexed.'
            WHERE citations @> jsonb_build_array(jsonb_build_object('chunk_id', OLD.id));
            RETURN NULL;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER redact_chunk_citations AFTER DELETE ON chunks
        FOR EACH ROW EXECUTE FUNCTION redact_chunk_citations()
    """)


def downgrade():
    op.execute("DROP TRIGGER redact_chunk_citations ON chunks")
    op.execute("DROP FUNCTION redact_chunk_citations()")
    op.execute("DROP INDEX messages_citations_idx")
