<#
The exercise for the platform's known single point of failure: cut the power to the storage machine
while the chatbot is in use, leave it off for a while, switch it back on, and write down what happens.

Every Kubernetes machine's disk lives on the storage machine, so all three lose their disk at once.
Nothing here is expected to stay up. The questions are: what does a visitor see and how soon, and does
the platform come back by itself once the storage machine returns, or does somebody have to act?

    .\Invoke-StorageLoss.ps1 -Yes

A hidden second process asks the chat service's /healthz and /readyz every second
(tests\Watch-ChatHealth.ps1). Every change in what Hyper-V, Proxmox and Kubernetes report goes to an
events file with its time, under notes\evidence\assets. The script only observes and restores power:
it repairs nothing, so that what it records is what the platform does unaided. It ends by saying
whether everything came back. If it did not, the next step is by hand: reset the three Kubernetes
machines (qm reset 101 on pve-1, 102 on pve-2, 103 on pve-3), then run Start-Cluster.ps1.

Deletes nothing, but it is a power cut to running disks. Needs -Yes.
#>

param(
    [int] $BaselineSeconds = 30,
    [int] $OutageSeconds   = 180,
    [int] $RecoveryMinutes = 20,
    [int] $SettleSeconds   = 120,
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml",
    [switch] $Yes
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\nodes.ps1')
if (-not $Yes) { throw "This cuts the power to $($StorageVm.Name), which holds the disk of every Kubernetes machine. Run again with -Yes if that is what you want." }

$env:KUBECONFIG = $Kubeconfig
$tests    = Join-Path $PSScriptRoot '..\..\tests'
$assets   = Join-Path $PSScriptRoot '..\..\..\notes\evidence\assets'
$stamp    = Get-Date -Format 'yyyy-MM-dd-HHmm'
$csv      = Join-Path $assets "storage-loss-$stamp.csv"
$events   = Join-Path $assets "storage-loss-$stamp-events.txt"
$stopFile = Join-Path $env:TEMP "storage-loss-$stamp.stop"

function Write-Event([string] $Text) {
    $line = '{0:HH:mm:ss}  {1}' -f (Get-Date), $Text
    Write-Host $line -ForegroundColor Cyan
    $line | Out-File $events -Append -Encoding utf8
}

# Everything below is asked with a short time limit and never throws: during the outage, not being
# answered is itself the finding.
function Get-Picture {
    & {
        $ErrorActionPreference = 'Continue'
        $nodes = @(kubectl get nodes --no-headers --request-timeout=4s 2>$null)
        $ready = @($nodes | Where-Object { $_ -match '\sReady(,\S+)?\s' }).Count
        $kubernetes = if ($nodes) { "$ready of 3 nodes Ready" } else { 'no answer' }

        $ha = @(ssh @SshOptions "root@$($ProxmoxNodes[0].Ip)" "timeout 8 ha-manager status | grep '^service vm:'" 2>$null)
        $proxmox = if ($ha) { ($ha | ForEach-Object { if ($_ -match 'vm:(\d+) \((\S+), ([^)]+)\)') { "$($Matches[1]) $($Matches[3])" } }) -join ', ' } else { 'no answer' }

        # Counted by health. Left out: a detached volume whose only user has finished (the nightly dump's).
        $states = "$(kubectl get volumes.longhorn.io -n longhorn-system --request-timeout=4s -o jsonpath='{range .items[*]}{.status.state}/{.status.robustness}/{.status.kubernetesStatus.workloadsStatus[*].podStatus},{end}' 2>$null)"
        $inUse = @($states -split ',' | Where-Object { $_ -and $_ -notmatch '^detached/unknown/(Succeeded|Failed| )*$' } | ForEach-Object { ($_ -split '/')[1] })
        $volumes = if (-not $states) { 'no answer' } elseif ($inUse) { (@($inUse | Group-Object | Sort-Object Name | ForEach-Object { "$($_.Count) $($_.Name)" }) -join ', ') } else { 'none in use' }

        $chat = "$(curl.exe -s -o NUL --ssl-no-revoke --cacert "$HOME\.eam\eam-ca.crt" --resolve 'chat.eam.test:443:10.50.0.200' --max-time 4 -w '%{http_code}' 'https://chat.eam.test/readyz')"
        $copies = "$(kubectl get cluster chatbot-db -n chatbot --request-timeout=4s -o jsonpath='{.status.readyInstances}' 2>$null)"
        if (-not $copies) { $copies = 'no answer' }
        "Kubernetes: $kubernetes | Proxmox guests: $proxmox | Volumes: $volumes | Database copies ready: $copies | Chat /readyz: $chat"
    }
}

# Writes the picture down each time it changes, for the given time. Returns the last one seen.
function Watch-For([int] $Seconds, [scriptblock] $Until) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    $last = ''
    while ((Get-Date) -lt $deadline) {
        $now = Get-Picture
        if ($now -ne $last) { Write-Event $now; $last = $now }
        if ($Until -and (& $Until $now)) { break }
        Start-Sleep -Seconds 5
    }
    $last
}

$healthy = { param($picture) $picture -match '3 of 3 nodes Ready' -and $picture -match 'Volumes: \d+ healthy \|' -and $picture -match 'copies ready: 3 ' -and $picture -match 'readyz: 200' -and $picture -match '101 started, 102 started, 103 started' }

$before = Get-Picture
if (-not (& $healthy $before)) { throw "Not everything is healthy to begin with, so the exercise would prove nothing. $before" }

try {
    Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-File', (Join-Path $tests 'Watch-ChatHealth.ps1'),
        '-CsvPath', $csv, '-StopFile', $stopFile, '-MaxMinutes', ([int] (($BaselineSeconds + $OutageSeconds) / 60) + $RecoveryMinutes + 5)
    Write-Event "Watching the chat service. Baseline for $BaselineSeconds s with everything up."
    Write-Event $before
    Start-Sleep -Seconds $BaselineSeconds

    Write-Event "POWER CUT: turning $($StorageVm.Name) off without warning. It stays off for $OutageSeconds s."
    Stop-VM -Name $StorageVm.Name -TurnOff -Force
    Watch-For $OutageSeconds | Out-Null

    Write-Event "REPAIR: switching $($StorageVm.Name) back on. Nothing else is touched for up to $RecoveryMinutes minutes."
    Start-VM -Name $StorageVm.Name
    $repair = Get-Date
    # Healthy once is not believed. For some seconds after an interruption Kubernetes repeats what it
    # knew before it, and storage volumes can turn "degraded" only afterwards (both seen on 2026-12-01).
    # So the healthy picture has to hold, unbroken, for the settle time before it counts.
    $healthySince = $null
    $deadline = $repair.AddMinutes($RecoveryMinutes)
    $last = ''
    while ((Get-Date) -lt $deadline) {
        $now = Get-Picture
        if ($now -ne $last) { Write-Event $now; $last = $now }
        if (& $healthy $now) { if (-not $healthySince) { $healthySince = Get-Date } } else { $healthySince = $null }
        if ($healthySince -and ((Get-Date) - $healthySince).TotalSeconds -ge $SettleSeconds) { break }
        Start-Sleep -Seconds 5
    }
    if ($healthySince -and ((Get-Date) - $healthySince).TotalSeconds -ge $SettleSeconds) {
        Write-Event ("CAME BACK BY ITSELF: everything healthy {0:N0} s after the storage machine was switched on, and it stayed healthy for the next $SettleSeconds s." -f ($healthySince - $repair).TotalSeconds)
    } else {
        Write-Event "DID NOT COME BACK BY ITSELF within $RecoveryMinutes minutes of the storage machine returning. Last seen: $last"
    }
    Start-Sleep -Seconds 10
}
finally {
    New-Item -ItemType File -Force $stopFile | Out-Null      # tells the watcher to finish
    Start-Sleep -Seconds 3
    if ((Get-VM -Name $StorageVm.Name).State -eq 'Off') { Start-VM -Name $StorageVm.Name; Write-Event "$($StorageVm.Name) was still off when the exercise ended; switched it back on." }
    Write-Host "Events: $events`nMeasurements: $csv"
}
