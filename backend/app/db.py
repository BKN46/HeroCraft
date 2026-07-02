from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import time
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import QueuePool

from .config import settings
from .services.metrics import increment, observe


class Base(DeclarativeBase):
    pass


class InstrumentedQueuePool(QueuePool):
    def _do_get(self):
        started = time.perf_counter()
        try:
            connection = super()._do_get()
            increment("db_pool.checkouts")
            return connection
        except SQLAlchemyTimeoutError:
            increment("db_pool.timeouts")
            raise
        finally:
            observe("db_pool.checkout_wait_ms", int((time.perf_counter() - started) * 1000))

    def _do_return_conn(self, record) -> None:
        increment("db_pool.checkins")
        super()._do_return_conn(record)


def _postgres_options() -> str | None:
    options = []
    if settings.db_idle_tx_timeout_ms:
        options.append(f"-c idle_in_transaction_session_timeout={settings.db_idle_tx_timeout_ms}")
    if settings.db_statement_timeout_ms:
        options.append(f"-c statement_timeout={settings.db_statement_timeout_ms}")
    return " ".join(options) or None


connect_args = {}
engine_kwargs = {"future": True}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False
    if settings.database_url.startswith("sqlite:///"):
        db_path = Path(settings.database_url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)
else:
    options = _postgres_options()
    if options:
        connect_args["options"] = options
    engine_kwargs.update(
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_recycle=settings.db_pool_recycle,
        poolclass=InstrumentedQueuePool,
    )


engine = create_engine(settings.database_url, connect_args=connect_args, **engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        if db.in_transaction():
            db.rollback()
        db.close()


def release_connection(db: Session, *, commit: bool = True) -> None:
    if db.in_transaction():
        if commit:
            db.commit()
        else:
            db.rollback()
    db.close()


def db_pool_snapshot() -> dict[str, int | float | str | None]:
    pool = engine.pool
    result: dict[str, int | str | None] = {"status": pool.status()}
    for key, method_name in (
        ("size", "size"),
        ("checked_in", "checkedin"),
        ("checked_out", "checkedout"),
        ("overflow", "overflow"),
    ):
        method = getattr(pool, method_name, None)
        if callable(method):
            try:
                result[key] = int(method())
            except Exception:
                result[key] = None
        else:
            result[key] = None
    return result


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
