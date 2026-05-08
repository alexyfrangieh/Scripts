# nfs_watchdog

Checks NFS server health and auto-restarts service(s) when dead or stuck.

## Health checks

- `systemctl is-active` for:
  - `nfs-server.service`
  - `rpcbind.service`
- `rpcinfo -p localhost` contains both `nfs` and `mountd`
- `showmount -e localhost` responds within timeout

## Files

- `nfs_watchdog.sh`: checker and recovery logic (`check` or `loop`)
- `nfs-watchdog.env.example`: settings
- `systemd/nfs-watchdog.service`: oneshot check unit
- `systemd/nfs-watchdog.timer`: runs check every 60s
- `install_systemd.sh`: installs unit files and enables timer

## Usage

Manual check once:
```bash
/home/sohdo/Scripts/tools/nfs_watchdog/nfs_watchdog.sh check
```

Loop mode (foreground):
```bash
/home/sohdo/Scripts/tools/nfs_watchdog/nfs_watchdog.sh loop
```

Install persistent systemd timer:
```bash
/home/sohdo/Scripts/tools/nfs_watchdog/install_systemd.sh
```

Override defaults:
```bash
sudo cp /home/sohdo/Scripts/tools/nfs_watchdog/nfs-watchdog.env.example /etc/nfs-watchdog.env
sudo nano /etc/nfs-watchdog.env
```
