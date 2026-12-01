#!/bin/bash
# Makes this Proxmox node part of the cluster and gives it its name for the shared disk.
# Runs on the node, as root. Safe to run again.
#
#   join-cluster.sh <cluster-name> <iscsi-name>              # on the first node: start the cluster
#   join-cluster.sh <cluster-name> <iscsi-name> <first-ip>   # on the others: join the cluster at first-ip
set -euo pipefail

cluster=$1; iscsi_name=$2; first_ip=${3:-}

# The storage machine only lets in nodes that give the name it was told to expect.
if ! grep -qx "InitiatorName=$iscsi_name" /etc/iscsi/initiatorname.iscsi; then
    echo "InitiatorName=$iscsi_name" > /etc/iscsi/initiatorname.iscsi
    systemctl restart iscsid
fi

if [ -f /etc/pve/corosync.conf ]; then
    echo "$(hostname) is already in a cluster."
elif [ -z "$first_ip" ]; then
    pvecm create "$cluster"
else
    # Joining over SSH uses the key the caller has just placed on the first node, so no password is typed.
    pvecm add "$first_ip" --use_ssh
fi

# A cluster only acts when a majority of its nodes agree; wait until this node sees that majority.
# Its shared settings folder is read-only for a moment while that happens, so check that it takes writes too.
for _ in $(seq 1 30); do
    if pvecm status 2>/dev/null | grep -q '^Quorate: *Yes' && touch /etc/pve/priv/authorized_keys 2>/dev/null; then
        pvecm status | grep -E '^(Name|Nodes|Quorate)'
        exit 0
    fi
    sleep 2
done
echo "$(hostname) did not reach a majority within a minute. Check: pvecm status" >&2
exit 1
