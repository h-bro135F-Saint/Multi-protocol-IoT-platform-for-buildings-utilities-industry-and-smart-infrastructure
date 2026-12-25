from alembic import context
from app.config import settings
from sqlalchemy import create_engine

url = context.get_x_argument(as_dictionary=True).get("url") or settings().database_url
engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1))
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
