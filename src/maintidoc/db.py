"""PostgreSQL connection settings for the local application."""

import os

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
