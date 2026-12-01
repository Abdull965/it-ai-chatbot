<#
Creates the three Kubernetes nodes as virtual machines inside Proxmox, one on each Proxmox node, with the
same names and addresses the Hyper-V ones had. Everything above them (k3s, the platform, the chatbot) is
then installed by the same scripts as before.

Run with your normal account, after 03-form-cluster.ps1. Needs the Ubuntu image that hyperv\00-prepare.ps1
downloads and checks. Refuses to run while a Hyper-V machine is still using one of the addresses.
Safe to run again: a machine that already exists is left alone.
#>

param(
    [string] $Image = 'E:\eam-vms\images\ubuntu-noble\noble-server-cloudimg-amd64.img'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

if (-not (Test-Path $Image)) { throw "Ubuntu image not found: $Image. Run hyperv\00-prepare.ps1 first." }
foreach ($node in $ProxmoxNodes) {
    $old = Get-VM -Name $node.Guest.Name -ErrorAction SilentlyContinue
    if ($old -and $old.State -ne 'Off') { throw "The Hyper-V machine $($node.Guest.Name) is still running and uses the same address. Shut it down first." }
}

$publicKey = (Get-Content "$SshKey.pub" -Raw).Trim()
$template  = Get-Content (Join-Path $PSScriptRoot 'cloud-init\user-data.yaml') -Raw
$staging   = Join-Path $env:TEMP "eam-guest-settings-$PID"
New-Item -ItemType Directory -Force $staging | Out-Null
try {
    # Each guest's first-boot settings go to every node, so that the guest can start on any of them.
    $settings = foreach ($node in $ProxmoxNodes) {
        $text = $template.Replace('{{HOSTNAME}}', $node.Guest.Name).Replace('{{SSH_PUBLIC_KEY}}', $publicKey) -replace "`r`n", "`n"
        $file = Join-Path $staging "$($node.Guest.Name)-user.yaml"
        [IO.File]::WriteAllText($file, $text, (New-Object Text.UTF8Encoding($false)))
        $file
    }
    foreach ($node in $ProxmoxNodes) {
        scp @SshOptions @settings "root@$($node.Ip):/var/lib/vz/snippets/"
        Assert-Ok "Copying first-boot settings to $($node.Name)"
    }
}
finally { Remove-Item $staging -Recurse -Force }

foreach ($node in $ProxmoxNodes) {
    $target = "root@$($node.Ip)"
    $guest  = $node.Guest
    Write-Host "`n=== $($guest.Name) on $($node.Name) ==="
    ssh @SshOptions $target "qm status $($guest.Id) >/dev/null 2>&1"
    if ($LASTEXITCODE -eq 0) { Write-Host "$($guest.Name) already exists."; continue }

    # A machine built earlier at this address had another identity; forget it, or SSH will refuse the new one.
    & { $ErrorActionPreference = 'Continue'; ssh-keygen -R $guest.Ip 2>$null | Out-Null }
    scp @SshOptions $Image (Join-Path $PSScriptRoot 'cluster\create-guest.sh') "${target}:/root/"
    Assert-Ok "Copying the Ubuntu image to $($node.Name)"
    # Proxmox reads the image's format from its name, and Ubuntu's ".img" is really qcow2.
    ssh @SshOptions $target "cd /root && mv -f $(Split-Path $Image -Leaf) ubuntu.qcow2 && sed -i 's/\r$//' create-guest.sh && bash create-guest.sh $($guest.Id) $($guest.Name) $($guest.Ip) /root/ubuntu.qcow2; status=`$?; rm -f ubuntu.qcow2 create-guest.sh; exit `$status"
    Assert-Ok "Creating $($guest.Name)"
}

# A guest is ready for k3s once its first-boot setup reports it is done, not merely when SSH answers.
foreach ($node in $ProxmoxNodes) {
    $guest = $node.Guest
    Write-Host "Waiting for $($guest.Name) to finish first boot ..."
    $deadline = (Get-Date).AddMinutes(15)
    $done = $false
    while (-not $done -and (Get-Date) -lt $deadline) {
        $ErrorActionPreference = 'Continue'     # refused connections are expected while the guest is still starting
        $status = ssh @SshOptions "eam@$($guest.Ip)" 'cloud-init status --wait' 2>$null
        $ErrorActionPreference = 'Stop'
        if ("$status" -match 'status: error') { throw "First-boot setup on $($guest.Name) reported an error. Check: cloud-init status --long" }
        # Exit code 2 means "finished, with warnings". That is still done.
        $done = $LASTEXITCODE -in 0, 2 -and "$status" -match 'status: done'
        if (-not $done) { Start-Sleep -Seconds 5 }
    }
    if (-not $done) { throw "First-boot setup on $($guest.Name) did not finish within 15 minutes." }
    Write-Host "$($guest.Name) is up on $($guest.Ip)."
}
