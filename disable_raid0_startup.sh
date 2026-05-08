#!/usr/bin/env bash
set -euo pipefail

# Permanently disable startup assembly/mount of the legacy RAID0 set.
# This script is intended to be run as root (for example: sudo ./disable_raid0_startup.sh).

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root: sudo $0" >&2
  exit 1
fi

timestamp="$(date +%Y%m%d-%H%M%S)"
marker="# disabled by disable_raid0_startup.sh (${timestamp})"

backup_file() {
  local f="$1"
  cp -a "$f" "${f}.bak-${timestamp}"
}

set_kv_bool() {
  local file="$1"
  local key="$2"
  local value="$3"
  if grep -qE "^${key}=" "$file"; then
    sed -i -E "s/^${key}=.*/${key}=${value}/" "$file"
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}

edit_fstab() {
  local f="/etc/fstab"
  awk -v marker="$marker" '
    /^[[:space:]]*#/ { print; next }
    $2 == "/mnt/raid0" { print marker " " $0; next }
    $1 == "/mnt/raid0" && $2 == "/srv/nfs/raid0" { print marker " " $0; next }
    { print }
  ' "$f" > "${f}.new"
  mv "${f}.new" "$f"
}

edit_mdadm_conf() {
  local f="/etc/mdadm/mdadm.conf"
  awk -v marker="$marker" '
    BEGIN { auto_set = 0 }
    /^[[:space:]]*#/ { print; next }
    $1 == "AUTO" { if (!auto_set) print "AUTO -all"; auto_set = 1; next }
    $1 == "ARRAY" && ($2 == "/dev/md/00raid" || $0 ~ /UUID=c8f8c684:38787c97:5f646166:e5433681/) {
      print marker " " $0
      next
    }
    { print }
    END {
      if (!auto_set) {
        print ""
        print "# Disable md auto-assembly for all arrays"
        print "AUTO -all"
      }
    }
  ' "$f" > "${f}.new"
  mv "${f}.new" "$f"
}

edit_exports() {
  local f="/etc/exports"
  if [[ -f "$f" ]]; then
    awk -v marker="$marker" '
      /^[[:space:]]*#/ { print; next }
      $1 == "/srv/nfs/raid0" { print marker " " $0; next }
      { print }
    ' "$f" > "${f}.new"
    mv "${f}.new" "$f"
  fi
}

stop_live_array() {
  systemctl stop srv-nfs-raid0.mount 2>/dev/null || true
  systemctl stop mnt-raid0.mount 2>/dev/null || true

  umount /srv/nfs/raid0 2>/dev/null || true
  umount /mnt/raid0 2>/dev/null || true

  for mddev in /dev/md127 /dev/md/00raid; do
    if [[ -b "${mddev}" ]]; then
      mdadm --stop "${mddev}" 2>/dev/null || true
    fi
  done
}

spin_down_members() {
  for disk in /dev/sdc /dev/sdd; do
    if [[ -b "${disk}" ]]; then
      hdparm -y "${disk}" >/dev/null 2>&1 || true
    fi
  done
}

echo "Backing up config files..."
backup_file /etc/fstab
backup_file /etc/mdadm/mdadm.conf
backup_file /etc/default/mdadm
if [[ -f /etc/exports ]]; then
  backup_file /etc/exports
fi

echo "Disabling RAID0 mounts in /etc/fstab..."
edit_fstab

echo "Disabling md auto-assembly in /etc/mdadm/mdadm.conf..."
edit_mdadm_conf

echo "Disabling mdadm autoscan/check daemon in /etc/default/mdadm..."
set_kv_bool /etc/default/mdadm AUTOCHECK false
set_kv_bool /etc/default/mdadm AUTOSCAN false
set_kv_bool /etc/default/mdadm START_DAEMON false

echo "Disabling RAID0 NFS export..."
edit_exports

echo "Rebuilding initramfs..."
update-initramfs -u

echo "Stopping live mounts/array..."
stop_live_array

echo "Spinning down former RAID member disks..."
spin_down_members

echo "Reloading systemd state..."
systemctl daemon-reload
if command -v exportfs >/dev/null 2>&1; then
  exportfs -ra || true
fi

echo "Verification:"
echo "--- /proc/mdstat ---"
cat /proc/mdstat
echo "--- mount checks ---"
findmnt /mnt/raid0 || true
findmnt /srv/nfs/raid0 || true
echo "--- lsblk (sdc/sdd/md) ---"
lsblk -o NAME,TYPE,SIZE,FSTYPE,MOUNTPOINT,STATE /dev/sdc /dev/sdd /dev/md127 2>/dev/null || true

echo "Done. Reboot and confirm the RAID0 drives remain inactive."
