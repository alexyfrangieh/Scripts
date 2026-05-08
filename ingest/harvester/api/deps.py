"""FastAPI dependencies."""
from __future__ import annotations

from typing import AsyncIterator

from fastapi import Depends

from ..db import Database, db


async def get_db() -> AsyncIterator[Database]:
    """Yield the global database wrapper."""
    yield db


DbDep = Depends(get_db)

