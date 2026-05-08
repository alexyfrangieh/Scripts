# tools Suite

General operations scripts for syncing, network monitoring, speed tests, and media downloads.

## Tree

```text
tools/
  nfs_watchdog/
  YTdown.py
  route_monitor.sh
  speedtest_logger.py
  synx.sh
  w98sync/
```

## Scripts

| Path | Type | What It Does |
|---|---|---|
| `tools/YTdown.py` | `python` | Interactive wrapper around `yt-dlp` for downloading media with guided option selection. |
| `tools/nfs_watchdog/` | `shell` | NFS health watchdog that checks NFS/RPC responsiveness and auto-restarts `nfs-server` when dead or stuck. |
| `tools/route_monitor.sh` | `shell` | Monitors route connectivity/latency and records attempts/log output for troubleshooting intermittent network paths. |
| `tools/speedtest_logger.py` | `python` | Runs periodic network speed tests and appends timestamped throughput/ping results to log files for trend tracking. |
| `tools/synx.sh` | `shell` | Interactive rsync helper for syncing directories with safer prompts and repeatable transfer options. |
| `tools/w98sync/` | `shell` | SMB1 mount + push-sync toolkit for mirroring Linux files into a Win98 share (`pool_win98`) with one-shot and watch modes. |
