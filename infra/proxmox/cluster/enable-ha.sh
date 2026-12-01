#!/bin/bash
# Puts the Kubernetes node machines under Proxmox's high availability: if the Proxmox node running one
# stops answering, the cluster restarts that machine on another node. Runs on any one node, as root.
# Safe to run again.
#
#   enable-ha.sh <vm-number>=<home-node> ...
set -euo pipefail

# Every member of the cluster, including any that happens to be switched off right now.
all_nodes=$(ls /etc/pve/nodes)

# When choosing where to restart a machine, look at how much memory and processor each node has already
# promised, not just at how many machines it runs.
pvesh set /cluster/options --crs ha=static,ha-rebalance-on-start=1

for pair in "$@"; do
    id=${pair%%=*}; home=${pair#*=}

    ha-manager status | grep -q "vm:$id " || ha-manager add "vm:$id" --state started --max_restart 1 --max_relocate 1

    # Each machine prefers its own node and goes back to it when that node returns, so that in normal
    # running no node carries two. With its home node down, the machine may run on either of the others.
    # While the home node is up Proxmox keeps it there: an attempt to move it by hand is refused. To
    # empty a node on purpose, put the node into maintenance mode.
    if ! ha-manager rules list --type node-affinity | grep -qw "home-$id"; then
        preference="$home:2"
        for node in $all_nodes; do [ "$node" = "$home" ] || preference="$preference,$node:1"; done
        ha-manager rules add node-affinity "home-$id" --resources "vm:$id" --nodes "$preference"
    fi
done

ha-manager rules list
ha-manager status
