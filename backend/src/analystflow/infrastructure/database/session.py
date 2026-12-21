"""Reusable SQLAlchemy session factory and explicit unit-of-work lifecycle helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from analystflow.core.errors import ServiceUnavailableError


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a deterministic SQLAlchemy Session factory bound to a single Engine."""
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@contextmanager
def session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Provide an explicit transactional unit of work that commits or rolls back safely."""
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def immediate_write_session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Transactional unit of work acquiring SQLite write locks before reading shared state."""
    session = session_factory()
    try:
        bind = session.get_bind()
        if isinstance(bind, Engine) and bind.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency yielding an isolated per-request Session without auto-commit."""
    session_factory: sessionmaker[Session] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise ServiceUnavailableError("Database session factory is not initialized.")

    session = session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
