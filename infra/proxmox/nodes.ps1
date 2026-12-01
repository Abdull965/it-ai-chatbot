# The Proxmox layer in one place. Dot-source this file; every script here reads the same plan.
#
# Each Proxmox node is a Hyper-V VM. Its network card's hardware address is fixed, because the installer
# finds the card by it. Each node runs one Kubernetes node as a VM of its own (the VM number is Proxmox's).

$ProxmoxNodes = @(
    @{ Name = 'pve-1'; Ip = '10.50.0.21'; Mac = '00155D500021'; Guest = @{ Id = 101; Name = 'k3s-1'; Ip = '10.50.0.11' } }
    @{ Name = 'pve-2'; Ip = '10.50.0.22'; Mac = '00155D500022'; Guest = @{ Id = 102; Name = 'k3s-2'; Ip = '10.50.0.12' } }
    @{ Name = 'pve-3'; Ip = '10.50.0.23'; Mac = '00155D500023'; Guest = @{ Id = 103; Name = 'k3s-3'; Ip = '10.50.0.13' } }
)

# One small machine holds the disk that all three nodes share, and doubles as the place installer discs are built.
$StorageVm = @{ Name = 'storage-1'; Ip = '10.50.0.30' }

$ClusterName = 'eam'
$IsoFolder   = 'E:\eam-vms\iso'
$SshKey      = "$HOME\.ssh\eam_cluster"
$SecretsDir  = "$HOME\.eam"        # outside the project, so secrets cannot reach Git

# accept-new: a freshly built machine is unknown to SSH, so its identity is recorded on first contact.
$SshOptions = @('-i', $SshKey, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=10', '-o', 'LogLevel=ERROR')
