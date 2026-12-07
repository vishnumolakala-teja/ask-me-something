from alembic import context

from backend.app.db import engine

if context.is_offline_mode():
    from backend.app.config import settings

    context.configure(url=settings().database_url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine().connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
