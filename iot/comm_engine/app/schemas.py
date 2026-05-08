from __future__ import annotations

import datetime as dt
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class HealthBundle(BaseModel):
    utc_ts: dt.datetime
    uptime_s: int
    load_1m: float
    disk_root_pct: int
    temp_c: Optional[float]
    extras: dict[str, Any] = Field(default_factory=dict)


class LeaseRequest(BaseModel):
    node_id: str
    window_s: int = 1200
    health: HealthBundle


class LeaseGrant(BaseModel):
    status: Literal["granted"]
    lease_id: str
    ttl_s: int
    manifest: dict[str, Any]


class LeaseDeny(BaseModel):
    status: Literal["busy"]
    retry_hint_s: int = 300


class LeaseComplete(BaseModel):
    lease_id: str
    metrics: dict[str, Any] = Field(default_factory=dict)


class TaskOffer(BaseModel):
    task_id: int
    command: str
    payload: dict[str, Any]


class TaskResult(BaseModel):
    task_id: int
    success: bool
    result: dict[str, Any] = Field(default_factory=dict)
