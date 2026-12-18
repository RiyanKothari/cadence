from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings


def _url(raw: str) -> str:
    # Render/Heroku style URLs come as postgres:// or postgresql://; async driver needs the +asyncpg suffix.
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://"):]
    return raw


class Base(DeclarativeBase):
    pass


_engine = None
_maker = None


def engine():
    global _engine, _maker
    if _engine is None:
        url = _url(get_settings().database_url)
        kw = {"connect_args": {"timeout": 30}} if url.startswith("sqlite") else {"pool_size": 20, "max_overflow": 30, "pool_pre_ping": True}
        _engine = create_async_engine(url, **kw)
        if url.startswith("sqlite"):
            from sqlalchemy import event

            @event.listens_for(_engine.sync_engine, "connect")
            def _wal(conn, _):            # local dev and tests only; production is Postgres
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
                cur.close()
        _maker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session() -> AsyncSession:
    engine()
    return _maker()  # type: ignore[misc]


async def init_db() -> None:
    from . import models  # noqa: F401  (register tables)
    async with engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def reset_engine() -> None:
    global _engine, _maker
    if _engine is not None:
        await _engine.dispose()
    _engine = _maker = None
