"""PostgreSQL connection settings for the local application."""

import os
from hashlib import sha256
from importlib.resources import files

import psycopg
from psycopg.rows import dict_row


def connect(dsn: str | None = None):
    if dsn is None:
        dsn = os.environ.get("MAINTIDOC_DSN")
    if dsn:
        return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)
    return psycopg.connect(
        host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.environ.get("POSTGRES_PORT", "55432")),
        dbname=os.environ.get("POSTGRES_DB", "maintidoc"),
        user=os.environ.get("POSTGRES_USER", "maintidoc"),
        password=os.environ["POSTGRES_PASSWORD"],
        row_factory=dict_row,
        connect_timeout=5,
    )


def migrate(conn):
    """Apply packaged migrations in order and verify the ledger on every run."""
    migrations = files("maintidoc").joinpath("migrations")
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(1689493501)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename text PRIMARY KEY,
                sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        known = dict(
            (row["filename"], row["sha256"])
            for row in conn.execute("SELECT filename, sha256 FROM schema_migrations")
        )
        for migration in sorted(migrations.iterdir(), key=lambda path: path.name):
            if not migration.name.endswith(".sql"):
                continue
            source = migration.read_text(encoding="utf-8")
            digest = sha256(source.encode()).hexdigest()
            if migration.name not in known:
                conn.execute(source)
                conn.execute(
                    "INSERT INTO schema_migrations (filename, sha256) VALUES (%s, %s)",
                    (migration.name, digest),
                )
            elif known[migration.name] != digest:
                raise ValueError(f"Applied migration has changed: {migration.name}")


if __name__ == "__main__":
    with connect() as connection:
        migrate(connection)
