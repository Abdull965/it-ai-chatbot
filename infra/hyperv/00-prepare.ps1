<#
Gets what the later scripts need that is not kept in Git: the Ubuntu disk image (for the storage machine,
which 02-create-node.ps1 makes, and for the three Kubernetes machines, which
..\proxmox\04-create-guests.ps1 makes) and the SSH key (for every machine).
Run once, with your normal account, before proxmox\00-create-storage.ps1.

Needs qemu-img on the PATH (winget install cloudbase.qemu-img). Safe to run again.
#>

param(
    # A dated build, not "current", so a rebuild months later starts from exactly the same system.
    [string] $ImageUrl    = 'https://cloud-images.ubuntu.com/noble/20261017/noble-server-cloudimg-amd64.img',
    [string] $ImageSha256 = '04e8f2461a16a44e78a370284471f29616cdd9baf1893df25807b71f985b6c94',
    [string] $ImageFolder = 'E:\eam-vms\images\ubuntu-noble',
    [string] $SshKey      = "$HOME\.ssh\eam_cluster"
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

$download = Join-Path $ImageFolder 'noble-server-cloudimg-amd64.img'
$baseDisk = Join-Path $ImageFolder 'noble-base.vhdx'
New-Item -ItemType Directory -Force $ImageFolder | Out-Null

if (-not (Test-Path $download)) {
    Write-Host "Downloading $ImageUrl ..."
    curl.exe -sSL --fail -o $download $ImageUrl
    Assert-Ok 'Downloading the Ubuntu image'
}

# The checksum is Ubuntu's published one for this build. A mismatch means a damaged or altered file.
$actual = (Get-FileHash $download -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $ImageSha256) {
    throw "The image's checksum is $actual, expected $ImageSha256. Delete $download and run this again."
}
Write-Host 'Image checksum matches.'

# Ubuntu publishes the image in qcow2 format; Hyper-V needs VHDX.
if (-not (Test-Path $baseDisk)) {
    qemu-img convert -f qcow2 -O vhdx -o subformat=dynamic $download $baseDisk
    Assert-Ok 'Converting the image to VHDX'
    Write-Host "Created $baseDisk"
}

# The nodes accept only this key. It has no passphrase so scripts can use it unattended, which means
# anyone who can read your user folder can administer the cluster. Keep it off shared machines.
if (-not (Test-Path $SshKey)) {
    New-Item -ItemType Directory -Force (Split-Path $SshKey) | Out-Null
    ssh-keygen -q -t ed25519 -N '""' -C 'eam-cluster' -f $SshKey
    Assert-Ok 'Creating the SSH key'
    Write-Host "Created SSH key $SshKey"
}

Write-Host 'Ready. Next: 01-network.ps1 (as administrator, once), then ..\proxmox\00-create-storage.ps1.'
