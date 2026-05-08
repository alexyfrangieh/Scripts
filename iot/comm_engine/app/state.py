from __future__ import annotations

import asyncio
import copy
import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class LeaseState:
    lease_id: str
    node_id: str
    expires_at: dt.datetime
    manifest: Dict[str, Any]
    ttl_s: int

    def remaining_seconds(self, now: dt.datetime) -> int:
        delta = self.expires_at - now
        return max(int(delta.total_seconds()), 0)

    def is_active(self, now: dt.datetime) -> bool:
        return self.expires_at > now


@dataclass
class NodeState:
    node_id: str
    last_seen_at: dt.datetime
    health: Dict[str, Any]
    last_lease_id: Optional[str] = None
    host_info: Dict[str, Any] = field(default_factory=dict)


class StateStore:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._nodes: Dict[str, NodeState] = {}
        self._active_lease: Optional[LeaseState] = None

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    def _get_or_create_node(self, node_id: str, now: dt.datetime) -> NodeState:
        node = self._nodes.get(node_id)
        if node is None:
            node = NodeState(node_id=node_id, last_seen_at=now, health={})
            self._nodes[node_id] = node
        return node

    def update_node_health(self, node_id: str, health: Dict[str, Any], host_info: Dict[str, Any], now: dt.datetime) -> NodeState:
        node = self._get_or_create_node(node_id, now)
        node.last_seen_at = now
        node.health = health
        if host_info:
            node.host_info = host_info
        return node

    def clear_expired_lease(self, now: dt.datetime) -> None:
        if self._active_lease and not self._active_lease.is_active(now):
            self._active_lease = None

    def grant_lease(self, node: NodeState, ttl_s: int, now: dt.datetime) -> LeaseState:
        lease = LeaseState(
            lease_id=str(uuid.uuid4()),
            node_id=node.node_id,
            expires_at=now + dt.timedelta(seconds=ttl_s),
            manifest={"tasks": [], "byte_budget_mb": 256},
            ttl_s=ttl_s,
        )
        self._active_lease = lease
        node.last_lease_id = lease.lease_id
        return lease

    def renew_lease(self, lease: LeaseState, ttl_s: int, now: dt.datetime) -> LeaseState:
        lease.expires_at = now + dt.timedelta(seconds=ttl_s)
        lease.ttl_s = ttl_s
        return lease

    def active_lease(self) -> Optional[LeaseState]:
        return self._active_lease

    def complete_lease(self, lease_id: str) -> bool:
        if self._active_lease and self._active_lease.lease_id == lease_id:
            self._active_lease = None
            return True
        return False

    async def list_nodes(self) -> List[NodeState]:
        async with self._lock:
            nodes = sorted(self._nodes.values(), key=lambda n: n.node_id)
            return copy.deepcopy(nodes)


STATE = StateStore()
