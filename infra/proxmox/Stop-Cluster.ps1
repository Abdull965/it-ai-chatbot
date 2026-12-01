<#
Shuts the whole cluster down cleanly, to give the PC its memory back (about 35 GB). Start-Cluster.ps1 brings it back.

Order matters:
  1. Proxmox is asked to shut the three Kubernetes machines down and given five minutes to do it. Left to
     a node's own shutdown they get one minute and are then killed (measured on 2026-11-25).
  2. The three Proxmox nodes are told to shut down at the same moment. One at a time would look to the
     others like a node failing.
  3. The storage machine goes last, because the guests' disks live on it.
#>

param(
    [int] $GuestShutdownSeconds = 300
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

function Get-VmsStillOn([string[]] $Names) { @($Names | ForEach-Object { Get-VM -Name $_ } | Where-Object State -ne 'Off') }

$nodeNames = @($ProxmoxNodes.Name)
$running   = Get-VmsStillOn $nodeNames
if ($running.Count -eq $nodeNames.Count) {
    $first = "root@$($ProxmoxNodes[0].Ip)"
    Write-Host 'Asking Proxmox to shut the Kubernetes machines down ...'
    foreach ($node in $ProxmoxNodes) {
        ssh @SshOptions $first "ha-manager crm-command stop vm:$($node.Guest.Id) $GuestShutdownSeconds"
        Assert-Ok "Asking for $($node.Guest.Name) to stop"
    }
    $deadline = (Get-Date).AddSeconds($GuestShutdownSeconds + 120)
    do {
        Start-Sleep -Seconds 5
        $states = ssh @SshOptions $first "ha-manager status | grep '^service vm:'"
        # No answer is not the same as "all stopped": keep asking until the deadline.
        if ($LASTEXITCODE -ne 0 -or -not $states) { $notStopped = @('no answer from Proxmox about the Kubernetes machines'); continue }
        $notStopped = @($states | Where-Object { $_ -notmatch ', stopped\)' })
    } while ($notStopped -and (Get-Date) -lt $deadline)
    if ($notStopped) { throw "Not every Kubernetes machine stopped: $($notStopped -join '; '). Nothing else has been shut down." }
} elseif ($running) {
    Write-Warning "Only $($running.Name -join ', ') of the Proxmox nodes are running, so the Kubernetes machines cannot be stopped in an orderly way first."
}

if ($running) {
    Write-Host "Shutting down $($running.Name -join ', ') ..."
    # Hyper-V's own "shut down" needs helper software in the guest that Proxmox does not carry, so each
    # node is asked over SSH instead.
    foreach ($node in $ProxmoxNodes) {
        & { $ErrorActionPreference = 'Continue'; ssh @SshOptions "root@$($node.Ip)" 'shutdown -h now' 2>$null }
    }
    $deadline = (Get-Date).AddMinutes(5)
    while ((Get-VmsStillOn $nodeNames) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
    $stillOn = Get-VmsStillOn $nodeNames
    if ($stillOn) { throw "$($stillOn.Name -join ', ') did not shut down within 5 minutes. The storage machine has been left running." }
}

if ((Get-VM -Name $StorageVm.Name).State -ne 'Off') {
    Write-Host "Shutting down $($StorageVm.Name) ..."
    Stop-VM -Name $StorageVm.Name
}
Get-VM | Format-Table Name, State -AutoSize
