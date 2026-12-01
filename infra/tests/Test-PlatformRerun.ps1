<#
Checks the promise in infra\README.md that the platform scripts are safe to run again: runs
01-metallb, 02-cert-manager, 03-longhorn and 04-monitoring a second time and confirms nothing changed.
"Nothing changed" means: every script succeeded, no running pod was replaced or restarted, the CA,
site certificate and Grafana password are the same, and services kept their addresses and volumes.

It really runs the install scripts, so it needs internet access for the chart downloads and takes several minutes.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $ScriptDir  = (Join-Path $PSScriptRoot '..\platform')
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

$platformNamespaces = 'kube-system', 'metallb-system', 'cert-manager', 'longhorn-system', 'monitoring'

# One line per long-running pod: identity and restart count. Finished hook jobs are left out on purpose:
# Helm is expected to run those on every upgrade.
function Get-PodState {
    foreach ($ns in $platformNamespaces) {
        kubectl get pods -n $ns --field-selector status.phase=Running --no-headers `
            -o custom-columns=N:.metadata.namespace,NAME:.metadata.name,UID:.metadata.uid,R:.status.containerStatuses[*].restartCount
    }
}

function Get-SecretData([string] $Ns, [string] $Name) {
    kubectl get secret $Name -n $Ns -o jsonpath='{.data}'
}

function Get-Snapshot {
    [pscustomobject]@{
        Pods      = @(Get-PodState | Sort-Object)
        CaSecret  = Get-SecretData 'cert-manager' 'eam-ca'
        SiteCert  = Get-SecretData 'monitoring' 'grafana-tls'
        Password  = Get-SecretData 'monitoring' 'grafana-admin'
        CaFile    = (Get-FileHash "$HOME\.eam\eam-ca.crt").Hash
        EntryIp   = kubectl get svc traefik -n kube-system -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
        Volumes   = @(kubectl get pvc -A --no-headers -o custom-columns=N:.metadata.name,V:.spec.volumeName | Sort-Object)
    }
}

$before = Get-Snapshot

foreach ($name in '01-metallb.ps1', '02-cert-manager.ps1', '03-longhorn.ps1', '04-monitoring.ps1') {
    $ok = $true
    try { & (Join-Path $ScriptDir $name) | Out-Null; if ($LASTEXITCODE -ne 0) { $ok = $false } }
    catch { $ok = $false; $why = $_.Exception.Message }
    Add-Result "$name runs again without error" $ok $(if ($ok) { 'completed' } else { "exit $LASTEXITCODE $why" })
}

$after = Get-Snapshot

$changedPods = @(Compare-Object $before.Pods $after.Pods | ForEach-Object { "$($_.SideIndicator) $(($_.InputObject -split '\s+')[0..1] -join '/')" })
Add-Result 'No running pod replaced or restarted' ($before.Pods.Count -gt 0 -and $changedPods.Count -eq 0) `
    $(if ($changedPods) { $changedPods -join '; ' } else { "$($before.Pods.Count) pods unchanged" })

foreach ($item in 'CaSecret', 'SiteCert', 'Password', 'CaFile', 'EntryIp') {
    Add-Result "$item unchanged" ($before.$item -and $before.$item -eq $after.$item) $(if ($before.$item -eq $after.$item) { 'same' } else { 'CHANGED' })
}
$volChanges = @(Compare-Object $before.Volumes $after.Volumes)
Add-Result 'Every claim kept its volume' ($before.Volumes.Count -gt 0 -and $volChanges.Count -eq 0) "$($before.Volumes.Count) claims"

Complete-Test 'platform-rerun-check'
