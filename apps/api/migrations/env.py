from alembic import context

from capstone_api.db import engine
from capstone_api.models import Base

if context.is_offline_mode():
    from capstone_api.config import settings

    context.configure(
        url=settings().db_url,
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine().connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()

