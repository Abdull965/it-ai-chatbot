#!/bin/bash
# Narrows who can reach a Proxmox node's management doors. Runs on each node, as root. Safe to run again.
#
#   harden-node.sh <admin-pc-ip> <node-ip> ...
#
# The nodes share one network with the Kubernetes machines they run. Without this, a program that broke
# out of a container could try the root password of the layer underneath it.
set -euo pipefail

# Root may log in over SSH with a key only. The password still opens the web page, for those who can reach it.
cat > /etc/ssh/sshd_config.d/eam.conf <<'EOF'
PermitRootLogin prohibit-password
PasswordAuthentication no
EOF
sshd -t
systemctl reload ssh

# Proxmox's own firewall, one file for the whole cluster. By default it trusts every address on the
# nodes' network for SSH and the web page, and that network includes the Kubernetes machines. So the
# rules name who may use those doors (this PC and the nodes themselves) and close them to everyone else.
# Traffic to and from the virtual machines is not affected.
rules=/etc/pve/firewall/cluster.fw
wanted=$(
    printf '[OPTIONS]\n\nenable: 1\npolicy_in: DROP\n\n[IPSET admins]\n\n'
    printf '%s\n' "$@"
    printf '\n[RULES]\n\n'
    printf 'IN ACCEPT -source +dc/admins -p tcp -dport 22,8006 -log nolog\n'
    printf 'IN DROP -p tcp -dport 22,8006,3128 -log nolog\n'
)
if [ "$(cat "$rules" 2>/dev/null)" != "$wanted" ]; then
    mkdir -p /etc/pve/firewall
    printf '%s\n' "$wanted" > "$rules"
fi
pve-firewall compile >/dev/null      # refuses a rules file it cannot understand
pve-firewall status
