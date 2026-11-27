"""Database engine configuration; importing this module does not connect."""

from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def database_url() -> str:
    value = os.getenv("DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError("DATABASE_URL is required for database operations")
    return value


def create_db_engine() -> Engine:
    return create_engine(database_url(), pool_pre_ping=True)
