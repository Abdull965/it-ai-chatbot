#!/bin/bash
# Creates one Kubernetes node as a virtual machine inside Proxmox, with its disk on the shared storage.
# Runs on the Proxmox node that should run it, as root. If the machine already exists it is not made again: its disk is brought to full size and it is started, if either is still to do.
#
#   create-guest.sh <vm-number> <name> <ip> <ubuntu-image>
#
# The machine's first-boot settings must already be on every node as local:snippets/<name>-user.yaml.
set -euo pipefail

id=$1; name=$2; ip=$3; image=$4

# Finishes the job on a machine that exists already, in case an earlier run stopped half way.
finish() {
    qm config "$id" | grep -q '^scsi0:.*size=60G' || qm disk resize "$id" scsi0 60G
    qm status "$id" | grep -q running || qm start "$id"
}

if qm status "$id" >/dev/null 2>&1; then
    echo "VM $id ($name) already exists."
    finish
    exit 0
fi

# Memory is fixed (no ballooning) because Kubernetes expects it not to change.
# "host" passes the real processor's features through; all three nodes sit on the same processor, so a
# running machine can still be moved between them.
qm create "$id" --name "$name" --memory 5120 --balloon 0 --cores 4 --cpu host \
    --net0 virtio,bridge=vmbr0 --scsihw virtio-scsi-single \
    --scsi0 "shared:0,import-from=$image" --ide2 shared:cloudinit --boot order=scsi0 \
    --serial0 socket --vga serial0 --agent enabled=1 --onboot 1 \
    --ipconfig0 "ip=$ip/24,gw=10.50.0.1" --nameserver '1.1.1.1 9.9.9.9' \
    --cicustom "user=local:snippets/$name-user.yaml"
finish
