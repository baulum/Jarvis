"""Test harness for Jarvis Commerce – SQLite only, no Postgres, no provider, no Keychain.

``schema`` builds the commerce tables twice: from the SQLAlchemy models and by running the real Alembic migration
``e9f0a1b2c3d4`` on an empty SQLite database. Constraint tests run against both, so models and migration cannot
drift apart unnoticed. Fakes (adapters, secret backend) exist only here, never in ``jarvis.commerce``.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, create_engine, event

from jarvis.commerce.config import CommerceConfig
from jarvis.commerce.guards import CommerceGuard
from jarvis.commerce.models import COMMERCE_TABLES
from jarvis.db.models import Base

CORE = Path(__file__).resolve().parents[3]
MIGRATION = CORE / "migrations" / "versions" / "20261210_e9f0a1b2c3d4_commerce.py"


def load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("commerce_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sqlite_engine(path: Path) -> Engine:
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn: Any, _rec: Any) -> None:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


def build_from_models(path: Path) -> Engine:
    engine = sqlite_engine(path)
    Base.metadata.create_all(engine, tables=COMMERCE_TABLES)
    return engine


def build_from_migration(path: Path) -> Engine:
    engine = sqlite_engine(path)
    migration = load_migration()
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            migration.upgrade()
    return engine


@pytest.fixture(params=["models", "migration"])
def schema(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    builder = build_from_models if request.param == "models" else build_from_migration
    engine = builder(tmp_path / f"{request.param}.db")
    yield engine
    engine.dispose()


class MemorySecrets:
    """In-memory stand-in for ``jarvis.secrets.secret_store``."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = dict(values or {})

    def get(self, name: str) -> str | None:
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        self.values[name] = value

    def exists(self, name: str) -> bool:
        return bool(self.values.get(name))


class Flag:
    def __init__(self, engaged: bool = False) -> None:
        self.engaged = engaged


def make_guard(tmp_path: Path, kill: Flag | None = None, **cfg: Any) -> CommerceGuard:
    return CommerceGuard(CommerceConfig(**cfg), tmp_path, kill)
