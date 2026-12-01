<#
The high-availability exercise at the Proxmox layer: cut the power to one Proxmox node while the platform
is in use, and time what happens. Proxmox should notice, restart that node's Kubernetes machine on another
node, and move it home again once the failed node is switched back on. Nothing is deleted.

    .\Invoke-NodeFailover.ps1 -Node pve-3 -Yes

A hidden second process requests two sites every second (tests\node-loss\Watch-Availability.ps1).
Every event and its time goes to an events file and the per-second measurements to a CSV, both under
notes\evidence\assets. Refuses to run without -Yes, or unless everything is healthy to begin with.
#>

param(
    [ValidateSet('pve-1', 'pve-2', 'pve-3')] [string] $Node = 'pve-3',
    [int] $BaselineSeconds = 30,
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml",
    [switch] $Yes
)

$ErrorActionPreference = 'Stop'
if (-not $Yes) { throw "This cuts the power to $Node. Run again with -Yes if that is what you want." }

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot '..\nodes.ps1')
$nodeLoss  = Join-Path $PSScriptRoot '..\..\tests\node-loss'
$assets    = Join-Path $PSScriptRoot '..\..\..\notes\evidence\assets'
$stamp     = Get-Date -Format 'yyyy-MM-dd-HHmm'
$csv       = Join-Path $assets "pve-failover-$stamp.csv"
$events    = Join-Path $assets "pve-failover-$stamp-events.txt"
$stopFile  = Join-Path $env:TEMP "pve-failover-$stamp.stop"
$namespace = 'node-loss-probe'

$failed   = $ProxmoxNodes | Where-Object Name -eq $Node
$guest    = $failed.Guest
$survivor = ($ProxmoxNodes | Where-Object Name -ne $Node)[0]

function Write-Event([string] $Text) {
    $line = '{0:HH:mm:ss}  {1}' -f (Get-Date), $Text
    Write-Host $line -ForegroundColor Cyan
    $line | Out-File $events -Append -Encoding utf8
}

# What Proxmox says about the guest, as "state on node" (for example "started on pve-3"), asked of a node that stays up.
function Get-HaState {
    $line = & { $ErrorActionPreference = 'Continue'; ssh @SshOptions "root@$($survivor.Ip)" "ha-manager status | grep 'vm:$($guest.Id) '" 2>$null }
    if ("$line" -match "vm:$($guest.Id) \((\S+), ([^)]+)\)") { "$($Matches[2]) on $($Matches[1])" } else { 'unknown' }
}

function Test-GuestReady {
    $line = & { $ErrorActionPreference = 'Continue'; kubectl get node $guest.Name --no-headers --request-timeout=3s 2>$null }
    "$line" -match '\sReady\s'
}

function Get-UnhealthyVolumeCount {
    # A detached volume whose only user has finished (the nightly dump's) has no health to report and
    # is not counted. One that a pod is waiting for is.
    $states = kubectl get volumes.longhorn.io -n longhorn-system -o jsonpath='{range .items[*]}{.status.state}/{.status.robustness}/{.status.kubernetesStatus.workloadsStatus[*].podStatus},{end}'
    @("$states" -split ',' | Where-Object { $_ -and $_ -notmatch '^attached/healthy/' -and $_ -notmatch '^detached/unknown/(Succeeded|Failed| )*$' }).Count
}

# Records each change in what Proxmox and Kubernetes report, until the wanted state is reached.
function Wait-ForState([string] $Wanted, [int] $Minutes) {
    $deadline = (Get-Date).AddMinutes($Minutes)
    $lastHa = ''; $lastReady = $null
    while ($true) {
        $ha = Get-HaState; $ready = Test-GuestReady
        if ($ha -ne $lastHa) { Write-Event "Proxmox: $($guest.Name) is $ha"; $lastHa = $ha }
        if ($ready -ne $lastReady) { Write-Event "Kubernetes: $($guest.Name) is $(if ($ready) { 'Ready' } else { 'NotReady' })"; $lastReady = $ready }
        if ($ha -match $Wanted -and $ready) { return }
        if ((Get-Date) -gt $deadline) { throw "Still '$ha' (Kubernetes Ready: $ready) after $Minutes minutes; wanted '$Wanted'." }
        Start-Sleep -Seconds 2
    }
}

function Wait-ForHealthyStorage {
    $deadline = (Get-Date).AddMinutes(30)
    while ((Get-UnhealthyVolumeCount) -ne 0) {
        if ((Get-Date) -gt $deadline) { throw 'Storage did not return to full health within 30 minutes.' }
        Start-Sleep -Seconds 10
    }
}

if ((Get-HaState) -ne "started on $Node") { throw "$($guest.Name) is not running on $Node to begin with: $(Get-HaState)." }
if (@(kubectl get nodes --no-headers | Where-Object { $_ -match '\sReady\s' }).Count -ne 3) { throw 'Not all three Kubernetes nodes are Ready before the test.' }

try {
    kubectl create namespace $namespace --dry-run=client -o yaml | kubectl apply -f - | Out-Null
    kubectl apply -n $namespace -f (Join-Path $nodeLoss 'probe-site.yaml') | Out-Null
    kubectl rollout status deployment/probe-site -n $namespace --timeout=180s | Out-Null
    Assert-Ok 'Starting the probe site'
    kubectl wait --for=condition=Ready certificate/probe-site-tls -n $namespace --timeout=120s | Out-Null
    Assert-Ok 'Probe site certificate'
    if ((Get-UnhealthyVolumeCount) -ne 0) { throw 'Storage is not fully healthy before the test. Fix that first.' }

    Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-File', (Join-Path $nodeLoss 'Watch-Availability.ps1'),
        '-LogPath', $csv, '-StopFile', $stopFile
    Write-Event "Watching availability. Baseline for $BaselineSeconds s with everything up."
    Start-Sleep -Seconds $BaselineSeconds

    Write-Event "POWER CUT: turning Proxmox node $Node off without warning. $($guest.Name) was running on it."
    Stop-VM -Name $Node -TurnOff -Force
    $cut = Get-Date
    Wait-ForState -Wanted "^started on (?!$([regex]::Escape($Node))$)" -Minutes 15
    Write-Event ("RECOVERED: {0} is running on another node and Ready in Kubernetes, {1:N0} s after the power cut." -f $guest.Name, ((Get-Date) - $cut).TotalSeconds)

    Write-Event 'Waiting for storage to return to three healthy copies of every volume.'
    Wait-ForHealthyStorage
    Write-Event 'Storage is fully healthy.'

    Write-Event "REPAIR: switching $Node back on."
    Start-VM -Name $Node
    $repair = Get-Date
    Wait-ForState -Wanted "^started on $([regex]::Escape($Node))$" -Minutes 15
    Write-Event ("HOME: {0} is back on {1} and Ready, {2:N0} s after {1} was switched on." -f $guest.Name, $Node, ((Get-Date) - $repair).TotalSeconds)
    Wait-ForHealthyStorage
    Write-Event 'Storage is fully healthy again. Exercise complete.'
    Start-Sleep -Seconds 20
}
finally {
    New-Item -ItemType File -Force $stopFile | Out-Null      # tells the watcher to finish
    Start-Sleep -Seconds 3
    if ((Get-VM -Name $Node).State -eq 'Off') { Start-VM -Name $Node; Write-Event "$Node was still off when the exercise ended; switched it back on." }
    kubectl delete namespace $namespace --ignore-not-found --wait=false | Out-Null
    if (Test-Path $csv) {
        $summary = & (Join-Path $nodeLoss 'Measure-Outage.ps1') -LogPath $csv | Format-Table -AutoSize | Out-String
        Write-Host $summary
        $summary | Out-File $events -Append -Encoding utf8
    }
    Write-Host "Events: $events`nMeasurements: $csv"
}
