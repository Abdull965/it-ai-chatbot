<#
Gets the Proxmox installer and makes one self-installing disc per node, so nobody clicks through an installer.

Run with your normal account, after the storage machine exists (it is where the discs are built: the tool
that makes them only runs on Debian, so it runs there in a Debian container). Safe to run again: a disc
that already exists is left alone.

The discs hold a hash of the root password, our SSH public key and the node's address. They are kept
outside Git, in the folder named in nodes.ps1. The root password itself is in the secrets folder.
#>

param(
    # The version and its checksum belong together: change both when moving to a newer Proxmox.
    [string] $IsoUrl    = 'https://enterprise.proxmox.com/iso/proxmox-ve_9.2-1.iso',
    [string] $IsoSha256 = '4e88fe416df9b527624a175f24c9aa07c714d3332afb1ee3dbf3879573ef2c6c',
    # The exact Debian 13 image the discs were built in on 2026-11-25, not whatever "13" points to later.
    # The disc tool installed inside it is not pinned: it is whatever Proxmox's package source offers.
    [string] $BuilderImage = 'docker.io/library/debian@sha256:3cda3ca472ce45507a5109c6a3907093e24d9ae67d55954c9a07a45665dafba2'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

$iso          = Join-Path $IsoFolder (Split-Path $IsoUrl -Leaf)
$passwordFile = Join-Path $SecretsDir 'pve-root-password'
$builder      = "eam@$($StorageVm.Ip)"
$work         = '/srv/discs'

$missing = @($ProxmoxNodes | Where-Object { -not (Test-Path (Join-Path $IsoFolder "$($_.Name)-auto.iso")) })
if (-not $missing) { Write-Host 'All installer discs already exist.'; return }

New-Item -ItemType Directory -Force $IsoFolder, $SecretsDir | Out-Null
if (-not (Test-Path $iso)) {
    Write-Host "Downloading $IsoUrl ..."
    curl.exe -sSL --fail -o $iso $IsoUrl
    Assert-Ok 'Downloading the Proxmox installer'
}
# The checksum is the one Proxmox publishes for this release. A mismatch means a damaged or altered file.
$actual = (Get-FileHash $iso -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $IsoSha256) { throw "The installer's checksum is $actual, expected $IsoSha256. Delete $iso and run this again." }
Write-Host 'Installer checksum matches.'

# One root password for the three nodes, made here once. It is needed to log in to the Proxmox web page.
if (-not (Test-Path $passwordFile)) {
    $bytes = New-Object byte[] 18
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText($passwordFile, ([Convert]::ToBase64String($bytes) -replace '[+/=]', 'x'))
    Write-Host "Created the Proxmox root password at $passwordFile"
}

ssh @SshOptions $builder "sudo install -d -o eam $work && (command -v podman >/dev/null || (sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq podman >/dev/null))"
Assert-Ok 'Preparing the storage machine to build discs'
ssh @SshOptions $builder "test -f $work/proxmox-ve.iso"
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Copying the installer to the storage machine ...'
    scp @SshOptions $iso "${builder}:$work/proxmox-ve.iso"
    Assert-Ok 'Copying the installer'
}
try {
    # The password is copied inside the try, so that whatever fails afterwards it is removed again.
    scp @SshOptions (Join-Path $PSScriptRoot 'discs\build-disc.sh') "$SshKey.pub" $passwordFile "${builder}:$work/"
    Assert-Ok 'Copying the build script, public key and password'
    ssh @SshOptions $builder "cd $work && mv -f $(Split-Path "$SshKey.pub" -Leaf) ssh-key.pub && mv -f pve-root-password root-password && sed -i 's/\r$//' build-disc.sh"
    Assert-Ok 'Laying out the build folder'

    foreach ($node in $missing) {
        $disc = "$($node.Name)-auto.iso"
        Write-Host "`n=== Building $disc ==="
        ssh @SshOptions $builder "sudo podman run --rm -v ${work}:/work $BuilderImage bash /work/build-disc.sh $($node.Name) $($node.Ip) $($node.Mac.ToLower()) $IsoSha256"
        Assert-Ok "Building $disc"
        scp @SshOptions "${builder}:$work/$disc" (Join-Path $IsoFolder $disc)
        Assert-Ok "Copying $disc back"

        # The copy on this PC must be the disc that was built, bit for bit.
        $built  = (ssh @SshOptions $builder "sha256sum $work/$disc").Split(' ')[0]
        $copied = (Get-FileHash (Join-Path $IsoFolder $disc) -Algorithm SHA256).Hash.ToLower()
        if ($built -ne $copied) { Remove-Item (Join-Path $IsoFolder $disc); throw "$disc changed while being copied." }
        Write-Host "$disc ready, SHA-256 $copied"
    }
}
finally {
    # The password and the discs that carry its hash do not stay on the storage machine.
    ssh @SshOptions $builder "sudo rm -f $work/root-password $work/pve-root-password $work/*-auto.iso"
}
