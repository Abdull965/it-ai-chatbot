<#
Creates the storage machine: a small Ubuntu VM whose second disk is offered to the three Proxmox nodes
over iSCSI. Every virtual machine inside Proxmox keeps its disk there, which is what lets a machine be
restarted on, or moved to, another node.

It is one machine, so it is a single point of failure for the Proxmox layer (see notes/decisions.md, D-032).
Run with your normal account. Safe to run again.
#>

param(
    [long]   $SharedDiskBytes = 250GB,      # grows as it is used; it does not take this much space on the PC at once
    [string] $VmRoot          = 'E:\eam-vms'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

$name       = $StorageVm.Name
$sharedDisk = Join-Path $VmRoot "$name\shared.vhdx"
$target     = "eam@$($StorageVm.Ip)"

if (-not (Get-VM -Name $name -ErrorAction SilentlyContinue)) {
    & (Join-Path $PSScriptRoot '..\hyperv\02-create-node.ps1') -Name $name -Ip $StorageVm.Ip -Cpus 2 -MemoryBytes 2GB -DiskBytes 30GB -VmRoot $VmRoot
}
if (-not (Test-Path $sharedDisk)) {
    New-VHD -Path $sharedDisk -SizeBytes $SharedDiskBytes -Dynamic | Out-Null
    Add-VMHardDiskDrive -VMName $name -Path $sharedDisk
    Write-Host "Attached the shared disk: $sharedDisk"
}

# Each Proxmox node introduces itself to the storage machine by this name; 03-form-cluster.ps1 sets the same one on the node.
$allowed = $ProxmoxNodes | ForEach-Object { "$($_.Ip)=iqn.2026-11.test.eam:$($_.Name)" }
scp @SshOptions (Join-Path $PSScriptRoot 'storage\setup-target.sh') "${target}:/tmp/setup-target.sh"
Assert-Ok 'Copying the storage setup script'
ssh @SshOptions $target "sed -i 's/\r$//' /tmp/setup-target.sh && sudo bash /tmp/setup-target.sh iqn.2026-11.test.eam:$name $($allowed -join ' ') && rm -f /tmp/setup-target.sh"
Assert-Ok 'Setting up the shared disk'
