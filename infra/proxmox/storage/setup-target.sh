#!/bin/bash
# Turns this machine into the shared disk for the Proxmox cluster: it offers its empty second disk over
# iSCSI, and only to the three Proxmox nodes. Runs on the storage machine, as root. Safe to run again.
#
#   setup-target.sh <target-name> <node-ip>=<node-iscsi-name> ...
set -euo pipefail

target=$1; shift

export DEBIAN_FRONTEND=noninteractive
if ! command -v targetcli >/dev/null; then
    apt-get update -qq
    apt-get install -y -qq targetcli-fb >/dev/null
fi

if ! targetcli ls /backstores/block/shared >/dev/null 2>&1; then
    # The disk to share is the one with nothing on it. Refuse to guess if that is not exactly one disk.
    mapfile -t empty < <(lsblk -dn -o NAME,TYPE | awk '$2 == "disk" {print $1}' | while read -r d; do
        [ -z "$(lsblk -n -o NAME "/dev/$d" | tail -n +2)" ] && [ -z "$(blkid "/dev/$d")" ] && echo "$d"; done)
    if [ "${#empty[@]}" -ne 1 ]; then
        echo "Expected exactly one empty disk to share, found ${#empty[@]}: ${empty[*]:-none}." >&2
        exit 1
    fi
    targetcli /backstores/block create name=shared dev="/dev/${empty[0]}"
fi

targetcli ls "/iscsi/$target" >/dev/null 2>&1 || targetcli /iscsi create "$target"
targetcli ls "/iscsi/$target/tpg1/luns/lun0" >/dev/null 2>&1 || targetcli "/iscsi/$target/tpg1/luns" create /backstores/block/shared

# Only machines that give one of these names may attach the disk, and the firewall only lets the
# nodes' addresses reach the port at all. There is no password on top (CHAP): the network is private.
ufw allow from 10.50.0.1 to any port 22 proto tcp >/dev/null
for pair in "$@"; do
    ip=${pair%%=*}; name=${pair#*=}
    targetcli ls "/iscsi/$target/tpg1/acls/$name" >/dev/null 2>&1 || targetcli "/iscsi/$target/tpg1/acls" create "$name"
    ufw allow from "$ip" to any port 3260 proto tcp >/dev/null
done
ufw --force enable >/dev/null

targetcli saveconfig >/dev/null
systemctl enable --now rtslib-fb-targetctl >/dev/null 2>&1
targetcli ls /iscsi
ufw status
