<#
Checks that monitoring is really collecting, not just running: Prometheus is scraping every node, no target
is down, a node figure comes back for each node, no serious alert is firing, and metrics-server answers
`kubectl top`. Prometheus is asked through the cluster's API, so no port needs opening.

Read-only: creates nothing in the cluster.
#>

param(
    [string]   $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string[]] $NodeIps    = @('10.50.0.11', '10.50.0.12', '10.50.0.13')
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

$prometheus = '/api/v1/namespaces/monitoring/services/monitoring-kube-prometheus-prometheus:9090/proxy'
function Invoke-Prometheus([string] $Path) {
    $raw = kubectl get --raw "$prometheus$Path"
    if ($LASTEXITCODE -ne 0 -or -not $raw) { return $null }
    ($raw | Out-String) | ConvertFrom-Json
}

function Get-TargetHosts($Targets, [string] $Job) {
    @($Targets | Where-Object { $_.labels.job -eq $Job -and $_.health -eq 'up' } |
        ForEach-Object { ($_.labels.instance -split ':')[0] } | Sort-Object -Unique)
}

$targets = (Invoke-Prometheus '/api/v1/targets?state=active').data.activeTargets
Add-Result 'Prometheus answers' ($null -ne $targets) "$(@($targets).Count) active targets"

$expected = ($NodeIps | Sort-Object) -join ', '
foreach ($job in 'node-exporter', 'kubelet') {
    $found = (Get-TargetHosts $targets $job) -join ', '
    Add-Result "$job scraped on every node" ($found -eq $expected) "up on: $found; expected: $expected"
}

$down = @($targets | Where-Object { $_.health -ne 'up' } | ForEach-Object { "$($_.labels.job) $($_.labels.instance): $($_.lastError)" })
Add-Result 'No scrape target is down' ($targets -and $down.Count -eq 0) $(if ($down) { $down -join '; ' } else { 'all up' })

# A real figure per node, not just "the target exists".
$memory = (Invoke-Prometheus '/api/v1/query?query=node_memory_MemAvailable_bytes').data.result
$withData = @($memory | Where-Object { [double] $_.value[1] -gt 0 }).Count
Add-Result 'Free-memory figure arrives for every node' ($withData -eq $NodeIps.Count) "$withData series with a value"

# Watchdog always fires on purpose (it proves alerting works); anything at warning or critical is a real problem.
$alerts = (Invoke-Prometheus '/api/v1/alerts').data.alerts | Where-Object { $_.state -eq 'firing' }
$serious = @($alerts | Where-Object { $_.labels.severity -in 'warning', 'critical' } | ForEach-Object { $_.labels.alertname } | Sort-Object -Unique)
Add-Result 'No warning or critical alert firing' ($null -ne $alerts -and $serious.Count -eq 0) `
    "firing: $((@($alerts | ForEach-Object { $_.labels.alertname }) | Sort-Object -Unique) -join ', ')"

$top = @(kubectl top nodes --no-headers | Where-Object { $_ -match '^\S+\s+\d+m' })
Add-Result 'metrics-server reports usage for every node (kubectl top)' ($top.Count -eq $NodeIps.Count) "$($top.Count) nodes reported"

Complete-Test 'monitoring-check'
