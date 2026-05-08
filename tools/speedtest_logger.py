#!/home/sohdo/venv/bin/python
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import speedtest


BASE_DIR = Path("/home/sohdo/Scripts/tools")
LOG_DIR = BASE_DIR / "logs" / "speedtest"
DISABLE_FLAG = BASE_DIR / "disable_speedtest_cron"


def run_speedtest() -> dict[str, object]:
    """Run a single speed test and return a JSON-serializable record."""
    now = datetime.now()
    record: dict[str, object] = {
        "timestamp": now.isoformat(timespec="seconds"),
        "status": "ok",
    }

    st = speedtest.Speedtest(timeout=30)
    st.get_best_server()

    download_bps = st.download()
    upload_bps = st.upload()
    ping_ms = st.results.ping
    server = st.results.server or {}

    record.update(
        {
            "ping_ms": round(ping_ms, 2) if ping_ms is not None else None,
            "download_mbps": round(download_bps / 1_000_000, 2),
            "upload_mbps": round(upload_bps / 1_000_000, 2),
            "server": {
                "id": server.get("id"),
                "name": server.get("name"),
                "sponsor": server.get("sponsor"),
                "host": server.get("host"),
            },
        }
    )

    return record


def main() -> None:
    # Allow the cron job to be paused without editing the system crontab.
    if DISABLE_FLAG.exists():
        print(f"Speedtest logging disabled via {DISABLE_FLAG}")
        return

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"speedtest-{datetime.now():%Y-%m-%d}.log"

    try:
        record = run_speedtest()
    except Exception as exc:  # pragma: no cover - operational logging only
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "status": "error",
            "error": str(exc),
        }

    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")

    # Also print a short summary for manual runs (cron output goes to syslog)
    if record.get("status") == "ok":
        print(
            f"{record['timestamp']} | ping {record['ping_ms']} ms | "
            f"down {record['download_mbps']} Mbps | up {record['upload_mbps']} Mbps"
        )
    else:
        print(f"{record['timestamp']} | speedtest failed: {record.get('error')}")


if __name__ == "__main__":
    main()
