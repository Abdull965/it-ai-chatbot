<#
Starts the whole cluster after Stop-Cluster.ps1 or a restart of the PC, in the order it needs:
the storage machine (the guests' disks live on it), then the Proxmox nodes one at a time, then, once
every node has the shared disk, the Kubernetes machines. It finishes when all three Kubernetes nodes
have reported in for themselves and are Ready, every storage volume in use has its three healthy
copies, and (if the chatbot is installed) the chatbot answers a real request. Safe to run when some
of it is already up.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

function Wait-ForPort([string] $Ip, [int] $Port, [int] $Minutes, [string] $What) {
    $deadline = (Get-Date).AddMinutes($Minutes)
    while ((Get-Date) -lt $deadline) {
        if (Test-NetConnection -ComputerName $Ip -Port $Port -InformationLevel Quiet -WarningAction SilentlyContinue) { return }
        Start-Sleep -Seconds 5
    }
    throw "$What did not answer on ${Ip}:$Port within $Minutes minutes."
}

# A Proxmox node needs all its memory at once. Windows can refuse that for a moment even when enough is
# free (seen on 2026-11-25), so a refusal is retried before it is believed.
function Start-NodeVm([string] $Name) {
    $vm = Get-VM -Name $Name
    if ($vm.State -eq 'Running') { return }
    $freeMb = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1KB
    $needMb = $vm.MemoryStartup / 1MB
    if ($freeMb -lt $needMb + 2048) { throw ("{0} needs {1:N0} MB and the PC has {2:N0} MB free. Close something and run this again." -f $Name, $needMb, $freeMb) }
    foreach ($attempt in 1..4) {
        try { Start-VM -Name $Name; return }
        catch {
            if ($attempt -eq 4) { throw }
            Write-Host "Windows would not start $Name yet ($($_.Exception.Message.Split("`n")[0])). Trying again in 20 s."
            Start-Sleep -Seconds 20
        }
    }
}

# Runs a kubectl query that is expected to fail while the cluster is still starting.
function Invoke-Quietly([scriptblock] $Query) { & { $ErrorActionPreference = 'Continue'; & $Query 2>$null } }

$started = Get-Date
if ((Get-VM -Name $StorageVm.Name).State -ne 'Running') { Start-VM -Name $StorageVm.Name }
Wait-ForPort $StorageVm.Ip 22 5 $StorageVm.Name      # the shared disk's own port is closed to this PC by its firewall

foreach ($node in $ProxmoxNodes) {
    Start-NodeVm $node.Name
    Wait-ForPort $node.Ip 8006 10 $node.Name
}

# A guest started before its node has attached the shared disk fails to start, and Proxmox gives up on
# it after one retry. So the guests are only asked for once every node has the disk.
Write-Host 'Proxmox nodes are up. Waiting for each to attach the shared disk ...'
foreach ($node in $ProxmoxNodes) {
    $deadline = (Get-Date).AddMinutes(5)
    do {
        $state = Invoke-Quietly { ssh @SshOptions "root@$($node.Ip)" 'pvesm status --storage shared 2>/dev/null | tail -1' }
        if ("$state" -match '\sactive\s') { break }
        Start-Sleep -Seconds 5
    } while ((Get-Date) -lt $deadline)
    if ("$state" -notmatch '\sactive\s') { throw "$($node.Name) did not attach the shared disk within 5 minutes." }
}
foreach ($node in $ProxmoxNodes) {
    ssh @SshOptions "root@$($ProxmoxNodes[0].Ip)" "ha-manager set vm:$($node.Guest.Id) --state started"
    Assert-Ok "Asking for $($node.Guest.Name) to start"
}

Write-Host 'Waiting for the Kubernetes nodes ...'
foreach ($node in $ProxmoxNodes) { Wait-ForPort $node.Guest.Ip 6443 15 $node.Guest.Name }
# A node set aside for maintenance reads "Ready,SchedulingDisabled". It is up, so it counts.
function Wait-ForReadyNodes {
    $deadline = (Get-Date).AddMinutes(10)
    do {
        $ready = @(Invoke-Quietly { kubectl --kubeconfig $Kubeconfig get nodes --no-headers } | Where-Object { $_ -match '\sReady(,\S+)?\s' }).Count
        if ($ready -eq $ProxmoxNodes.Count) { return }
        Start-Sleep -Seconds 5
    } while ((Get-Date) -lt $deadline)
    throw "Only $ready of $($ProxmoxNodes.Count) Kubernetes nodes are Ready after 10 minutes."
}
Wait-ForReadyNodes

# "Ready" can be an old answer. For most of a minute after its machines have been reset or switched
# back on, Kubernetes repeats what it knew before (seen on 2026-11-29: this script said the cluster
# was up 22 s after a reset, three minutes before it was). Each node signs in every ten seconds, so
# a node is believed only once its sign-in time has moved on twice while this script watched.
function Get-NodeSignIns { "$(Invoke-Quietly { kubectl --kubeconfig $Kubeconfig get leases -n kube-node-lease -o jsonpath='{range .items[*]}{.metadata.name}={.spec.renewTime},{end}' })" -split ',' | Where-Object { $_ } }
$seen = @{}
$deadline = (Get-Date).AddMinutes(10)
do {
    foreach ($signIn in Get-NodeSignIns) {
        $name, $time = $signIn -split '=', 2
        if (-not $seen.ContainsKey($name)) { $seen[$name] = New-Object System.Collections.Generic.HashSet[string] }
        [void] $seen[$name].Add($time)
    }
    # Three different times seen for a node means two sign-ins happened while watching.
    $live = @($ProxmoxNodes | Where-Object { $seen.ContainsKey($_.Guest.Name) -and $seen[$_.Guest.Name].Count -ge 3 }).Count
    if ($live -eq $ProxmoxNodes.Count) { break }
    Start-Sleep -Seconds 5
} while ((Get-Date) -lt $deadline)
if ($live -ne $ProxmoxNodes.Count) {
    $quiet = @($ProxmoxNodes | Where-Object { -not ($seen.ContainsKey($_.Guest.Name) -and $seen[$_.Guest.Name].Count -ge 3) } | ForEach-Object { $_.Guest.Name }) -join ', '
    throw "Only $live of $($ProxmoxNodes.Count) Kubernetes nodes are signing in after 10 minutes, although all are listed as Ready. Not signing in: $quiet."
}
# Now that every node has reported for itself, "Ready" is asked again: this time the answer is current.
Wait-ForReadyNodes

# Kubernetes being Ready is not the service being ready: volumes are unusable until their copies are back.
Write-Host 'Kubernetes nodes are Ready. Waiting for storage volumes to be healthy ...'
$deadline = (Get-Date).AddMinutes(20)
do {
    # Each volume as "state/health/state of the pods that use it". A volume whose only user has finished
    # is "detached/unknown": it has no health to report until something attaches it (the nightly dump's
    # volume is like this all day). Counting it made this script fail on 2026-11-29 with everything
    # working. A detached volume that a pod is waiting for is still counted as not ready.
    $states = "$(Invoke-Quietly { kubectl --kubeconfig $Kubeconfig get volumes.longhorn.io -n longhorn-system -o jsonpath='{range .items[*]}{.status.state}/{.status.robustness}/{.status.kubernetesStatus.workloadsStatus[*].podStatus},{end}' })" -split ',' | Where-Object { $_ }
    $unhealthy = @($states | Where-Object { $_ -notmatch '^attached/healthy/' -and $_ -notmatch '^detached/unknown/(Succeeded|Failed| )*$' }).Count
    if ($states -and $unhealthy -eq 0) { break }
    Start-Sleep -Seconds 10
} while ((Get-Date) -lt $deadline)
if (-not $states -or $unhealthy) { throw "Storage is not healthy after 20 minutes ($unhealthy of $(@($states).Count) volumes)." }

# The last word goes to a real request, which cannot be an old answer: if the chatbot is installed, it
# must say through the HTTPS entry point that it can reach its database. A platform without the
# chatbot yet (part way through a build) ends on the checks above.
$chatInstalled = [bool] (Invoke-Quietly { kubectl --kubeconfig $Kubeconfig get deployment chat -n chatbot --ignore-not-found -o name })
if ($chatInstalled) {
    Write-Host 'Storage is healthy. Waiting for the chatbot to answer ...'
    $deadline = (Get-Date).AddMinutes(15)
    do {
        $code = Invoke-Quietly { curl.exe -s -o NUL --ssl-no-revoke --cacert "$HOME\.eam\eam-ca.crt" --resolve 'chat.eam.test:443:10.50.0.200' --max-time 5 -w '%{http_code}' 'https://chat.eam.test/readyz' }
        if ("$code" -eq '200') { break }
        Start-Sleep -Seconds 5
    } while ((Get-Date) -lt $deadline)
    if ("$code" -ne '200') { throw "The nodes and storage are up, but the chatbot does not answer after 15 minutes (https://chat.eam.test/readyz gave '$code')." }
}

$inUse = @($states | Where-Object { $_ -match '^attached/' }).Count
Write-Host ("Cluster is up after {0:N0} s: 3 nodes Ready, {1} volumes in use and healthy, {2} not in use{3}." -f ((Get-Date) - $started).TotalSeconds, $inUse, (@($states).Count - $inUse), $(if ($chatInstalled) { ', the chatbot answering' } else { '' }))
kubectl --kubeconfig $Kubeconfig get nodes
