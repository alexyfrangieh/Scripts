# w98sync

Push-sync Linux files into a Win98 shared folder (`pool_win98`) using SMB1.

## Files

- `w98sync.env.example`: template config
- `w98sync_mount.sh`: mount `//host/share` locally
- `w98sync_unmount.sh`: unmount local mountpoint
- `w98sync_sync_once.sh`: one-shot `rsync` push
- `w98sync_watch.sh`: watch source path and auto-sync on changes

## Setup

1. Copy config template:
```bash
mkdir -p ~/.config/w98sync
cp /home/sohdo/Scripts/tools/w98sync/w98sync.env.example ~/.config/w98sync/w98sync.env
```

2. Edit `~/.config/w98sync/w98sync.env`:
- set `W98_USER`
- set `W98_PASS`
- adjust `W98_SOURCE` if needed

For your current Win98 host (`SLEIMANF` / `POOL_WIN98`), guest access is open, so this works:
- `W98_USER="guest"`
- `W98_PASS=""`
- `W98_NETBIOS="SLEIMANF"` (recommended for old NetBIOS/139 mounts)

3. Install dependency once:
```bash
sudo apt-get update
sudo apt-get install -y cifs-utils
```

## Use

One-shot:
```bash
/home/sohdo/Scripts/tools/w98sync/w98sync_sync_once.sh
```

Continuous watch-sync:
```bash
/home/sohdo/Scripts/tools/w98sync/w98sync_watch.sh
```

Stop watch-sync with `Ctrl+C`.
