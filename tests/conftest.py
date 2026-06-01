from __future__ import annotations

import asyncio
import os
import tempfile

import pytest
import pytest_asyncio

# Override DB to use a temp in-memory path before any app import
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./data/test_store.db"
os.environ["SKIP_PIPELINE"] = "true"
os.environ["LOG_LEVEL"] = "WARNING"


@pytest_asyncio.fixture(scope="function")
async def db():
    """Provide a clean async DB connection for each test."""
    import aiosqlite
    from app.database import _SCHEMA_SQL

    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name

    async with aiosqlite.connect(db_path) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.executescript(_SCHEMA_SQL)
        await conn.commit()
        yield conn

    os.unlink(db_path)


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()
