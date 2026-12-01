#!/bin/bash
# Builds a Proxmox installer disc that installs by itself, with one node's answers baked in.
# Runs inside a Debian 13 container, with the folder holding the original disc mounted at /work.
#
#   build-disc.sh <node-name> <node-ip> <network-card-address> <original-disc-sha256>
#
# Reads from /work: proxmox-ve.iso, root-password (deleted by the caller afterwards), ssh-key.pub.
# Writes /work/<node-name>-auto.iso. Only a hash of the password goes into the disc.
set -euo pipefail

name=$1; ip=$2; mac=$3; iso_sha256=$4
cd /work

# Proxmox publishes the tool that prepares discs in its own package source. The container starts empty
# every time, so the tool is installed on every run.
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq wget ca-certificates xorriso whois >/dev/null
wget -q https://enterprise.proxmox.com/debian/proxmox-archive-keyring-trixie.gpg -O /usr/share/keyrings/proxmox-archive-keyring.gpg
cat > /etc/apt/sources.list.d/pve.sources <<'EOF'
Types: deb
URIs: http://download.proxmox.com/debian/pve
Suites: trixie
Components: pve-no-subscription
Signed-By: /usr/share/keyrings/proxmox-archive-keyring.gpg
EOF
apt-get update -qq
apt-get install -y -qq proxmox-auto-install-assistant >/dev/null

echo "$iso_sha256  proxmox-ve.iso" | sha256sum --check --quiet

password_hash=$(tr -d '\r\n' < root-password | mkpasswd -s -m yescrypt)
answers=$(mktemp)
cat > "$answers" <<EOF
[global]
keyboard = "en-gb"
country = "gb"
fqdn = "$name.eam.test"
mailto = "root@localhost"
timezone = "Europe/London"
root-password-hashed = "$password_hash"
root-ssh-keys = ["$(tr -d '\r\n' < ssh-key.pub)"]

[network]
source = "from-answer"
cidr = "$ip/24"
dns = "1.1.1.1"
gateway = "10.50.0.1"
# The card is picked by its hardware address, which 02-create-node.ps1 fixes on the Hyper-V side.
filter.ID_NET_NAME_MAC = "*$mac"

[disk-setup]
filesystem = "ext4"
disk-list = ["sda"]
EOF

proxmox-auto-install-assistant validate-answer "$answers"
proxmox-auto-install-assistant prepare-iso proxmox-ve.iso --fetch-from iso --answer-file "$answers" --output "$name-auto.iso"
rm -f "$answers"
sha256sum "$name-auto.iso"
