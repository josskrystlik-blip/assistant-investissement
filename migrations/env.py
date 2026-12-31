from alembic import context
from sqlalchemy import create_engine, pool

from trading_assistant.shared.config import Settings

if context.is_offline_mode():
    raise SystemExit("Les migrations s'exécutent seulement sur une base connectée.")

connection = context.config.attributes.get("connection")
if connection is not None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(Settings().database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
