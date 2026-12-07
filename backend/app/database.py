"""The database connection and the session each request receives.

Code that opens sessions reads `database.SessionLocal` and `database.engine`
when it runs, so a test can point the whole app at another database.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from . import config
from . import models  # noqa: F401  Registers the account isolation listeners for every session.


if config.DATABASE_URL.startswith("sqlite:///"):
    Path(config.DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(config.DATABASE_URL, connect_args={"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False)


def get_db(request: Request):
    owner_email = getattr(request.state, "user_email", None)
    db = SessionLocal(info={"owner_email": owner_email} if owner_email else {})
    try: yield db
    finally: db.close()


def dialect_insert(db: Session):
    """The INSERT construct for the session's database, which supports ON CONFLICT upserts."""
    return postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
