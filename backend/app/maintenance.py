"""Apply the configured retention policy to conversation, audit and usage records."""

from .config import settings
from .db import engine, run


def main():
    days = settings().retention_days
    with engine().begin() as conn:
        for table in ("messages", "audit_logs", "usage_metrics"):
            count = run(
                conn,
                f"""DELETE FROM {table}
                WHERE created_at < now() - (:days * interval '1 day')""",
                days=days,
            ).rowcount
            print(f"{table}: {count} expired rows removed")
        run(
            conn,
            """DELETE FROM conversations c WHERE c.created_at < now() - (:days * interval '1 day')
            AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.conversation_id=c.id)""",
            days=days,
        )


if __name__ == "__main__":
    main()
