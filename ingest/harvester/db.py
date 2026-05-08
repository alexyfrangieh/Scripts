"""Async PostgreSQL helpers for the Harvester query interface."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Iterable, List, Mapping, Optional, Sequence

try:
    from psycopg_pool import AsyncConnectionPool
    from psycopg.rows import dict_row
except ImportError as exc:  # pragma: no cover - surfaced during runtime
    raise RuntimeError(
        "psycopg_pool (psycopg 3) is required for the Harvester database module.\n"
        "Install with: pip install psycopg[binary,pool]"
    ) from exc

from .settings import DatabaseSettings

LOGGER = logging.getLogger(__name__)


class Database:
    """Connection pool wrapper enforcing safe, parameterised access."""

    def __init__(self, settings: Optional[DatabaseSettings] = None) -> None:
        self.settings = settings or DatabaseSettings.from_env()
        self._pool: Optional[AsyncConnectionPool] = None

    async def open(self) -> None:
        """Initialise the connection pool if it is not already available."""
        if self._pool is not None and not self._pool.closed:
            return
        LOGGER.info(
            "Opening PostgreSQL pool (host=%s db=%s min=%s max=%s)",
            self.settings.host,
            self.settings.database,
            self.settings.min_pool_size,
            self.settings.max_pool_size,
        )
        self._pool = AsyncConnectionPool(
            conninfo=self.settings.dsn(),
            min_size=self.settings.min_pool_size,
            max_size=self.settings.max_pool_size,
            timeout=self.settings.timeout_seconds,
            open=False,
            kwargs={"row_factory": dict_row},
        )
        # ensure pool is ready
        await self._pool.open(wait=True)

    async def close(self) -> None:
        """Tear down the pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> AsyncConnectionPool:
        if self._pool is None:
            raise RuntimeError("Database pool has not been initialised. Call await db.open() first.")
        return self._pool

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        """Provide a pooled connection."""
        async with self.pool.connection() as conn:
            yield conn

    async def execute(self, query: str, params: Optional[Mapping[str, Any]] = None) -> None:
        """Execute a statement without returning rows."""
        async with self.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params or {})

    async def execute_many(
        self,
        query: str,
        param_stream: Iterable[Mapping[str, Any]],
    ) -> None:
        """Execute the same statement with multiple parameter sets."""
        async with self.connection() as conn:
            async with conn.cursor() as cur:
                await cur.executemany(query, list(param_stream))

    async def fetch_all(
        self,
        query: str,
        params: Optional[Mapping[str, Any]] = None,
    ) -> List[Mapping[str, Any]]:
        """Fetch all rows as dictionaries."""
        async with self.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params or {})
                rows = await cur.fetchall()
        return rows

    async def fetch_one(
        self,
        query: str,
        params: Optional[Mapping[str, Any]] = None,
    ) -> Optional[Mapping[str, Any]]:
        """Fetch a single row (or None)."""
        async with self.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params or {})
                row = await cur.fetchone()
        return row

    async def ping(self) -> bool:
        """Verify the database connection is healthy."""
        try:
            await self.fetch_one("SELECT 1 AS alive;")
            return True
        except Exception:  # pragma: no cover - network failures
            LOGGER.exception("Database ping failed")
            return False


# Global instance used by the FastAPI application.
db = Database()


async def lifespan(app: Any) -> AsyncIterator[None]:
    """FastAPI lifespan hook to manage the connection pool."""
    await db.open()
    try:
        yield
    finally:
        await db.close()


async def ensure_connected(timeout: int = 30) -> None:
    """Utility used by diagnostics scripts to wait for database availability."""
    deadline = asyncio.get_event_loop().time() + timeout
    last_exc: Optional[Exception] = None
    while asyncio.get_event_loop().time() < deadline:
        try:
            await db.open()
            if await db.ping():
                return
        except Exception as exc:  # pragma: no cover - start up path
            last_exc = exc
        await asyncio.sleep(1.0)
    raise RuntimeError("Database failed to become ready") from last_exc
