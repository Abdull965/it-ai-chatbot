#!/bin/bash
# Connects the cluster to the shared disk and prepares it to hold virtual machine disks.
# Runs once, on any one node, as root: Proxmox passes storage settings on to the other nodes. Safe to run again.
#
#   add-shared-storage.sh <storage-ip> <target-name>
set -euo pipefail

portal=$1; target=$2
device="/dev/disk/by-path/ip-$portal:3260-iscsi-$target-lun-0"

# "san" is the connection to the storage machine; nothing is stored on it directly.
pvesm status --storage san >/dev/null 2>&1 || pvesm add iscsi san --portal "$portal" --target "$target" --content none
pvesm scan iscsi "$portal" >/dev/null     # makes this node log in now rather than at its next check

for _ in $(seq 1 30); do [ -e "$device" ] && break; sleep 2; done
[ -e "$device" ] || { echo "The shared disk did not appear at $device." >&2; exit 1; }

# The disk is divided up with LVM, so each virtual machine disk is a volume any node can open.
if ! vgs shared >/dev/null 2>&1; then
    if [ -n "$(blkid "$device")" ]; then
        echo "The shared disk already holds something that is not ours; refusing to overwrite it." >&2
        exit 1
    fi
    pvcreate "$device"
    vgcreate shared "$device"
fi
pvesm status --storage shared >/dev/null 2>&1 || pvesm add lvm shared --vgname shared --shared 1 --content images

# First-boot settings for guests are small files kept on each node's own disk.
grep -A3 '^dir: local$' /etc/pve/storage.cfg | grep -q 'content.*snippets' || pvesm set local --content iso,vztmpl,backup,import,snippets
pvesm status
