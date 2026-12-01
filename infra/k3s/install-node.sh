#!/usr/bin/env bash
# Installs k3s on this machine as a control-plane node. Runs on the node itself, as root.
#
#   install-node.sh first <node-ip> <version> <installer-sha256>              # start a new cluster
#   install-node.sh join  <node-ip> <version> <installer-sha256> <server-ip>  # join the cluster at server-ip
#
# The shared cluster secret is read from /tmp/k3s-token (copied there by the caller) and then deleted.
# It goes into a root-only config file rather than the command line, where other users could see it.
set -euo pipefail

role="$1"
node_ip="$2"
version="$3"
installer_sha256="$4"
server_ip="${5:-}"

api_address="10.50.0.10"      # reserved for a shared address in front of all three API servers
token_file="/tmp/k3s-token"
installer="/tmp/k3s-install.sh"

if [[ "$role" != "first" && "$role" != "join" ]]; then
    echo "Role must be 'first' or 'join', got '$role'." >&2
    exit 1
fi
if [[ "$role" == "join" && -z "$server_ip" ]]; then
    echo "A joining node needs the address of a running server." >&2
    exit 1
fi
if systemctl is-active --quiet k3s; then
    echo "k3s is already running on $(hostname); nothing to do."
    rm -f "$token_file"
    exit 0
fi
if [[ ! -s "$token_file" ]]; then
    echo "Cluster token not found at $token_file." >&2
    exit 1
fi

install -d -m 700 /etc/rancher/k3s
config=/etc/rancher/k3s/config.yaml
umask 077
{
    echo "token: \"$(cat "$token_file")\""
    echo "node-ip: $node_ip"
    # Every address the API may be reached on has to be named in its certificate.
    echo "tls-san:"
    echo "  - $api_address"
    echo "  - 10.50.0.11"
    echo "  - 10.50.0.12"
    echo "  - 10.50.0.13"
    # Passwords and keys held by the cluster are encrypted before they are written to its database.
    echo "secrets-encryption: true"
    echo "disable:"
    # k3s ships a basic load balancer; we use MetalLB instead, and the two would fight over addresses.
    echo "  - servicelb"
    # Its built-in storage keeps data on one node only. Longhorn replaces it, so nothing can pick it by accident.
    echo "  - local-storage"
    if [[ "$role" == "first" ]]; then
        echo "cluster-init: true"      # start the built-in etcd database that the other nodes will join
    else
        echo "server: https://$server_ip:6443"
    fi
} > "$config"
rm -f "$token_file"

# Fetch the installer that belongs to this exact release and refuse to run it if it is not the file we expect.
tag="${version//+/%2B}"
curl -sfL "https://raw.githubusercontent.com/k3s-io/k3s/$tag/install.sh" -o "$installer"
echo "$installer_sha256  $installer" | sha256sum --check --quiet
INSTALL_K3S_VERSION="$version" sh "$installer" server
rm -f "$installer"

# The service starts before the node has registered, so wait until it reports Ready.
echo "Waiting for $(hostname) to become Ready ..."
for _ in $(seq 1 60); do
    if k3s kubectl get node "$(hostname)" 2>/dev/null | grep -q ' Ready '; then
        echo "$(hostname) is Ready."
        exit 0
    fi
    sleep 5
done
echo "$(hostname) did not become Ready within 5 minutes. Check: journalctl -u k3s" >&2
exit 1
