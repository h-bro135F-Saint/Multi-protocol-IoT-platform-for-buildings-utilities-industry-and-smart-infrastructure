"""Creates ChirpStack's own database and login next to the platform's. Safe to run repeatedly."""

import os

import psycopg
from psycopg import sql

from app.config import settings


def main() -> None:
    password = sql.Literal(os.environ["CHIRPSTACK_DB_PASSWORD"])
    with psycopg.connect(settings().database_url, autocommit=True) as db:
        exists = db.execute("SELECT 1 FROM pg_roles WHERE rolname = 'chirpstack'").fetchone()
        verb = sql.SQL("ALTER" if exists else "CREATE")
        db.execute(sql.SQL("{} ROLE chirpstack LOGIN PASSWORD {}").format(verb, password))
        if not db.execute("SELECT 1 FROM pg_database WHERE datname = 'chirpstack'").fetchone():
            db.execute("CREATE DATABASE chirpstack OWNER chirpstack")
        # ChirpStack must not be able to open the customers' data.
        db.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(db.info.dbname)))
    with psycopg.connect(settings().database_url, dbname="chirpstack", autocommit=True) as db:
        db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")


if __name__ == "__main__":
    main()
