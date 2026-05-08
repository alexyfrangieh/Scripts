from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List

from .config import settings
from .schemas import LeaseRequest
from .state import STATE, LeaseState, NodeState


async def handle_lease_request(payload: LeaseRequest) -> tuple[bool, LeaseState | None, int]:
    now = dt.datetime.utcnow()
    ttl = min(payload.window_s, settings.lease_ttl_seconds)
    async with STATE.lock:
        STATE.clear_expired_lease(now)
        payload_data = payload.health.model_dump()
        extras = payload_data.pop("extras", {})
        node = STATE.update_node_health(
            node_id=payload.node_id,
            health=payload_data,
            host_info=extras.get("host_info", {}),
            now=now,
        )

        active = STATE.active_lease()
        if active and active.is_active(now) and active.node_id != node.node_id:
            return False, None, active.remaining_seconds(now)

        if active and active.node_id == node.node_id:
            renewed = STATE.renew_lease(active, ttl, now)
            return True, renewed, ttl

        lease = STATE.grant_lease(node, ttl, now)
        return True, lease, ttl


async def complete_lease(lease_id: str) -> bool:
    async with STATE.lock:
        return STATE.complete_lease(lease_id)


async def list_nodes() -> List[NodeState]:
    return await STATE.list_nodes()
