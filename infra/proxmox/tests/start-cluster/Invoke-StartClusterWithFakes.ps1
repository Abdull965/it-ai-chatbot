<#
Used by Test-StartClusterLogic.ps1. Runs the real Start-Cluster.ps1 once with every outside command
replaced by a PowerShell function that answers from a scenario: kubectl, ssh, curl.exe, Get-VM,
Start-VM, Test-NetConnection. Start-Sleep moves a fake clock instead of waiting, and Get-Date reads
that clock, so a 20-minute wait takes a moment. Writes down how the script ended and what it printed.

Run it in a process of its own (the test does): the fakes are global functions. The script is also
given a kubeconfig that does not exist, so if a fake were ever bypassed, kubectl would reach nothing.
#>

param(
    [Parameter(Mandatory)] [string] $ScenarioPath,
    [Parameter(Mandatory)] [string] $ResultPath,
    [Parameter(Mandatory)] [string] $StartScript
)

$global:S = Get-Content $ScenarioPath -Raw | ConvertFrom-Json
$global:Clock = [datetime] '2026-12-01T00:00:00'
$global:LeaseCalls = 0
$global:Unanswered = New-Object System.Collections.Generic.List[string]

function global:Start-Sleep([int] $Seconds) { $global:Clock = $global:Clock.AddSeconds($Seconds) }
function global:Get-Date { $global:Clock }
function global:Get-VM { [pscustomobject]@{ Name = $args[1]; State = 'Running' } }
function global:Start-VM { $global:Unanswered.Add("Start-VM $args"); throw 'fake: Start-VM must not be called' }
function global:Test-NetConnection { $true }
function global:ssh {
    $global:LASTEXITCODE = 0
    $line = $args -join ' '
    if ($line -match 'pvesm status') { 'shared  iscsi  active  100  1  99  1.00%' }
    elseif ($line -match 'ha-manager set') { }
    else { $global:Unanswered.Add("ssh $line"); $global:LASTEXITCODE = 255 }
}
function global:curl.exe { $global:LASTEXITCODE = 0; $global:S.readyz }
function global:kubectl {
    $global:LASTEXITCODE = 0
    $line = $args -join ' '
    $s = $global:S
    switch -regex ($line) {
        ' get nodes --no-headers' { $s.nodes; return }
        ' get leases ' {
            $global:LeaseCalls++
            # A live node's kubelet renews its lease every 10 s; the script polls every 5 s.
            $renewals = [math]::Floor(($global:Clock - [datetime] '2026-12-01T00:00:00').TotalSeconds / 10)
            (@($s.leases | ForEach-Object {
                $t = if ($_.frozen) { '2026-11-30T20:00:00.000000Z' } else { ([datetime] '2026-12-01T00:00:00').AddSeconds(10 * $renewals).ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }
                "$($_.name)=$t," }) -join '')
            return
        }
        ' get volumes\.longhorn\.io ' { if ($s.volumes) { (@($s.volumes) -join ',') + ',' } else { '' }; return }
        ' get deployment chat ' { if ($s.chatInstalled) { 'deployment.apps/chat' }; return }
        ' get nodes$' { $s.nodes; return }
        default { $global:Unanswered.Add("kubectl $line"); $global:LASTEXITCODE = 1 }
    }
}

$printed = New-Object System.Collections.Generic.List[string]
$failure = $null
try { & $StartScript -Kubeconfig 'C:\does-not-exist\fake-kubeconfig.yaml' 6>&1 | ForEach-Object { $printed.Add("$_") } }
catch { $failure = $_.Exception.Message }

[pscustomobject]@{
    Error         = $failure
    Printed       = @($printed)
    FakeSeconds   = ($global:Clock - [datetime] '2026-12-01T00:00:00').TotalSeconds
    LeaseCalls    = $global:LeaseCalls
    Unanswered    = @($global:Unanswered)
} | ConvertTo-Json -Depth 4 | Out-File $ResultPath -Encoding utf8
