from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from asset_library.core.config import ensure_sqlite_parent, get_database_url


def _default_database_url() -> str:
    return get_database_url()


def make_engine(database_url: str | None = None) -> Engine:
    """Create an engine with connection behavior suitable for SQLite or MySQL."""
    url = database_url or _default_database_url()
    connect_args: dict[str, object] = {}
    engine_options: dict[str, object] = {"pool_pre_ping": True}

    if url.startswith("sqlite"):
        ensure_sqlite_parent(url)
        connect_args["check_same_thread"] = False
        engine_options["connect_args"] = connect_args
    elif url.startswith("mysql+"):
        engine_options["connect_args"] = {"charset": "utf8mb4"}

    engine = create_engine(url, **engine_options)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_connection: object, _connection_record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
