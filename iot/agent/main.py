from __future__ import annotations

import asyncio
import datetime as dt
import os
import platform
import signal
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import httpx


DEFAULT_WINDOW_S = 20 * 60
LOG_TAIL_CHARS = 4096


@dataclass
class AgentConfig:
    base_url: str
    node_id: str
    api_token: str | None = None
    window_s: int = DEFAULT_WINDOW_S
    log_paths: Sequence[Path] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "AgentConfig":
        raw_paths = os.getenv("RENDEZVOUS_LOG_PATHS", "")
        paths = [Path(p.strip()) for p in raw_paths.split(",") if p.strip()]
        return cls(
            base_url=os.environ["RENDEZVOUS_BASE_URL"],
            node_id=os.getenv("RENDEZVOUS_NODE_ID", os.uname().nodename),
            api_token=os.getenv("RENDEZVOUS_API_TOKEN"),
            window_s=int(os.getenv("RENDEZVOUS_WINDOW_S", DEFAULT_WINDOW_S)),
            log_paths=paths,
        )


class RendezvousAgent:
    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        self.client = httpx.AsyncClient(base_url=config.base_url, timeout=30.0)
        if config.api_token:
            self.client.headers["Authorization"] = f"Bearer {config.api_token}"
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._stop_event.set)

        async with self.client:
            while not self._stop_event.is_set():
                try:
                    await self._attempt_session()
                except Exception as exc:  # noqa: BLE001
                    print(f"[agent] session attempt failed: {exc}")
                    await asyncio.sleep(30)

    async def _attempt_session(self) -> None:
        health_payload = await self._build_health_payload()
        response = await self.client.post(
            "/lease/request",
            json={"node_id": self.config.node_id, "window_s": self.config.window_s, "health": health_payload},
        )
        response.raise_for_status()

        data = response.json()
        if data.get("status") != "granted":
            retry_hint = data.get("retry_hint_s", 300)
            await asyncio.sleep(retry_hint)
            return

        lease_id = data["lease_id"]
        ttl = data.get("ttl_s", self.config.window_s)
        print(f"[agent] lease {lease_id} granted for {ttl}s")

        await self._handle_active_session(lease_id, ttl)

    async def _handle_active_session(self, lease_id: str, ttl_s: int) -> None:
        # TODO: stream logs, run tasks, upload data using lease manifest
        await asyncio.sleep(max(ttl_s - 5, 1))

        await self.client.post("/lease/complete", json={"lease_id": lease_id, "metrics": {}})
        print(f"[agent] lease {lease_id} completed")

    async def _build_health_payload(self) -> dict:
        now = dt.datetime.utcnow()
        uptime_s = await asyncio.to_thread(read_uptime_seconds)
        load_1m = await asyncio.to_thread(read_loadavg)
        disk_pct = await asyncio.to_thread(read_root_usage_pct)
        temp_c = await asyncio.to_thread(read_cpu_temperature)
        host_info = await asyncio.to_thread(collect_host_info)

        return {
            "utc_ts": now.isoformat() + "Z",
            "uptime_s": uptime_s,
            "load_1m": load_1m,
            "disk_root_pct": disk_pct,
            "temp_c": temp_c,
            "extras": {
                "logs": await self._collect_logs(),
                "host_info": host_info,
            },
        }

    async def _collect_logs(self) -> dict[str, str]:
        logs: dict[str, str] = {}
        for path in self.config.log_paths:
            if not path.exists():
                continue
            try:
                content = await asyncio.to_thread(path.read_text)
                logs[path.name] = content[-LOG_TAIL_CHARS:]
            except Exception as exc:  # noqa: BLE001
                logs[path.name] = f"<error reading log: {exc}>"
        return logs


def read_uptime_seconds() -> int:
    try:
        content = Path("/proc/uptime").read_text().split()[0]
        return int(float(content))
    except FileNotFoundError:
        return 0


def read_loadavg() -> float:
    try:
        content = Path("/proc/loadavg").read_text().split()[0]
        return float(content)
    except FileNotFoundError:
        return 0.0


def read_root_usage_pct() -> int:
    stat = os.statvfs("/")
    used = stat.f_blocks - stat.f_bfree
    return int(used / stat.f_blocks * 100) if stat.f_blocks else 0


def read_cpu_temperature() -> float | None:
    candidates = [
        Path("/sys/class/thermal/thermal_zone0/temp"),
        Path("/sys/class/hwmon/hwmon0/temp1_input"),
    ]
    for path in candidates:
        if not path.exists():
            continue
        try:
            return round(float(path.read_text().strip()) / 1000.0, 1)
        except (ValueError, OSError):
            continue
    return None


def collect_host_info() -> dict[str, str]:
    uname = platform.uname()
    info = {
        "system": uname.system,
        "release": uname.release,
        "kernel": uname.version.split(" ", 1)[0],
        "machine": uname.machine,
        "hostname": uname.node,
    }
    os_release = read_os_release()
    info.update(os_release)
    if "pretty_name" not in info:
        info["pretty_name"] = f"{uname.system} {uname.release}"
    return info


def read_os_release() -> dict[str, str]:
    path = Path("/etc/os-release")
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text().splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.lower()] = value.strip('"')
    return data


async def main() -> None:
    config = AgentConfig.from_env()
    agent = RendezvousAgent(config)
    await agent.run()


if __name__ == "__main__":
    asyncio.run(main())
