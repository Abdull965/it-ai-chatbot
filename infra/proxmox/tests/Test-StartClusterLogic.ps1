<#
Checks the waits in Start-Cluster.ps1 without touching a machine: that a node is believed only once its
lease has been renewed twice, that the volume rule passes and fails the right volumes, and that the
chatbot's answer is required when it is installed. The real script is run each time with every outside
command answered from a scenario (start-cluster\Invoke-StartClusterWithFakes.ps1) and a fake clock.

The "now" volume list is the real one read from the cluster on 2026-11-30.

    .\Test-StartClusterLogic.ps1
    .\Test-StartClusterLogic.ps1 -StartScript <a changed copy>   # to see the checks fail
#>

param(
    [string] $StartScript = (Join-Path $PSScriptRoot '..\Start-Cluster.ps1')
)

. (Join-Path $PSScriptRoot '..\..\tests\lib\Results.ps1')
$StartScript = (Resolve-Path $StartScript).Path
$harness = Join-Path $PSScriptRoot 'start-cluster\Invoke-StartClusterWithFakes.ps1'
$work = Join-Path $env:TEMP "start-cluster-logic-$PID"
New-Item -ItemType Directory -Force $work | Out-Null

$readyNodes = @('k3s-1   Ready   control-plane,etcd   24h   v1.37.2+k3s1', 'k3s-2   Ready   control-plane,etcd   24h   v1.37.2+k3s1', 'k3s-3   Ready   control-plane,etcd   24h   v1.37.2+k3s1')
$liveLeases = @(@{ name = 'k3s-1' }, @{ name = 'k3s-2' }, @{ name = 'k3s-3' })
# Read from the cluster on 2026-11-30 (the dump's volume is detached between nightly runs).
$volumesNow = @('detached/unknown/Succeeded') + @('attached/healthy/Running') * 6

function Invoke-Scenario([string] $Name, [hashtable] $Scenario) {
    $defaults = @{ nodes = $readyNodes; leases = $liveLeases; volumes = $volumesNow; chatInstalled = $true; readyz = '200' }
    foreach ($k in $defaults.Keys) { if (-not $Scenario.ContainsKey($k)) { $Scenario[$k] = $defaults[$k] } }
    $scenarioPath = Join-Path $work "$Name.json"; $resultPath = Join-Path $work "$Name.result.json"
    $Scenario | ConvertTo-Json -Depth 6 | Out-File $scenarioPath -Encoding utf8
    powershell -NoProfile -ExecutionPolicy Bypass -File $harness -ScenarioPath $scenarioPath -ResultPath $resultPath -StartScript $StartScript | Out-Null
    Get-Content $resultPath -Raw | ConvertFrom-Json
}
function Get-Summary($r) { "error: $($r.Error); fake time $($r.FakeSeconds) s; lease reads $($r.LeaseCalls); $(@($r.Printed -match 'Cluster is up') -join '')" }

try {
    $r = Invoke-Scenario 'now' @{}
    Add-Result 'The cluster as it is now passes' (-not $r.Error -and ($r.Printed -match 'Cluster is up after \d+ s: 3 nodes Ready, 6 volumes in use and healthy, 1 not in use, the chatbot answering')) (Get-Summary $r)
    Add-Result 'A node is believed only after two lease renewals (3 different times seen)' (-not $r.Error -and $r.LeaseCalls -ge 3 -and $r.FakeSeconds -ge 20) (Get-Summary $r)

    $r = Invoke-Scenario 'stale-leases' @{ leases = @(@{ name = 'k3s-1'; frozen = $true }, @{ name = 'k3s-2'; frozen = $true }, @{ name = 'k3s-3'; frozen = $true }) }
    Add-Result 'Ready but no lease renewed (the old-answer case) fails' ($r.Error -match 'Only 0 of 3 Kubernetes nodes are signing in') (Get-Summary $r)

    $r = Invoke-Scenario 'one-stale' @{ leases = @(@{ name = 'k3s-1' }, @{ name = 'k3s-2' }, @{ name = 'k3s-3'; frozen = $true }) }
    Add-Result 'One node not renewing fails (2 of 3)' ($r.Error -match 'Only 2 of 3') (Get-Summary $r)

    $r = Invoke-Scenario 'lease-missing' @{ leases = @(@{ name = 'k3s-1' }, @{ name = 'k3s-2' }) }
    Add-Result 'A node with no lease at all fails (2 of 3)' ($r.Error -match 'Only 2 of 3') (Get-Summary $r)

    $r = Invoke-Scenario 'not-ready' @{ nodes = @($readyNodes[0], $readyNodes[1], 'k3s-3   NotReady   control-plane,etcd   24h   v1.37.2+k3s1') }
    Add-Result 'A NotReady node fails before the lease wait' ($r.Error -match 'Only 2 of 3 Kubernetes nodes are Ready' -and $r.LeaseCalls -eq 0) (Get-Summary $r)

    $r = Invoke-Scenario 'cordoned' @{ nodes = @($readyNodes[0], $readyNodes[1], 'k3s-3   Ready,SchedulingDisabled   control-plane,etcd   24h   v1.37.2+k3s1') }
    Add-Result 'A cordoned but Ready node is accepted' (-not $r.Error) (Get-Summary $r)

    # The volume rule.
    $r = Invoke-Scenario 'dump-failed' @{ volumes = @('detached/unknown/Failed') + @('attached/healthy/Running') * 6 }
    Add-Result 'Detached volume whose last user failed: not counted (passes)' (-not $r.Error) (Get-Summary $r)
    $r = Invoke-Scenario 'dump-two-pods' @{ volumes = @('detached/unknown/Succeeded Failed') + @('attached/healthy/Running') * 6 }
    Add-Result 'Detached volume with two finished users: passes' (-not $r.Error) (Get-Summary $r)
    $r = Invoke-Scenario 'waiting-pod' @{ volumes = @('detached/unknown/Pending') + @('attached/healthy/Running') * 6 }
    Add-Result 'Detached volume that a pod is waiting for: fails after 20 minutes' ($r.Error -match 'Storage is not healthy after 20 minutes \(1 of 7') (Get-Summary $r)
    $r = Invoke-Scenario 'waiting-and-finished' @{ volumes = @('detached/unknown/Succeeded Pending') + @('attached/healthy/Running') * 6 }
    Add-Result 'Detached volume with one finished and one waiting pod: fails' ($r.Error -match 'Storage is not healthy') (Get-Summary $r)
    $r = Invoke-Scenario 'degraded' @{ volumes = @('attached/degraded/Running') + @('attached/healthy/Running') * 6 }
    Add-Result 'Degraded volume in use: fails' ($r.Error -match 'Storage is not healthy') (Get-Summary $r)
    $r = Invoke-Scenario 'detached-running' @{ volumes = @('detached/unknown/Running') + @('attached/healthy/Running') * 6 }
    Add-Result 'Detached volume whose pod says Running: fails' ($r.Error -match 'Storage is not healthy') (Get-Summary $r)
    $r = Invoke-Scenario 'faulted-finished' @{ volumes = @('detached/faulted/Succeeded') + @('attached/healthy/Running') * 6 }
    Add-Result 'Faulted volume (all copies lost) whose user has finished: fails' ($r.Error -match 'Storage is not healthy') (Get-Summary $r)
    $r = Invoke-Scenario 'detached-no-user' @{ volumes = @('detached/unknown/') + @('attached/healthy/Running') * 6 }
    Add-Result 'Detached volume with no pod recorded at all: passes (nothing is waiting for it)' (-not $r.Error) (Get-Summary $r)
    $r = Invoke-Scenario 'no-volumes' @{ volumes = @() }
    Add-Result 'No answer from storage: fails' ($r.Error -match 'Storage is not healthy after 20 minutes \(0 of 0') (Get-Summary $r)

    # The final request.
    $r = Invoke-Scenario 'chat-down' @{ readyz = '503' }
    Add-Result 'Chatbot installed but not ready: fails after 15 minutes with the code' ($r.Error -match "readyz gave '503'") (Get-Summary $r)
    $r = Invoke-Scenario 'chat-unreachable' @{ readyz = '000' }
    Add-Result 'Chatbot installed but unreachable: fails with the code' ($r.Error -match "readyz gave '000'") (Get-Summary $r)
    $r = Invoke-Scenario 'no-chat' @{ chatInstalled = $false; readyz = '000' }
    Add-Result 'Chatbot not installed yet: the request is skipped and the script passes' (-not $r.Error -and ($r.Printed -match 'not in use\.$')) (Get-Summary $r)

    $all = Get-ChildItem $work -Filter '*.result.json' | ForEach-Object { Get-Content $_.FullName -Raw | ConvertFrom-Json }
    $missed = @($all | ForEach-Object { $_.Unanswered }) | Where-Object { $_ }
    Add-Result 'Every outside command was answered by a fake' (-not $missed) ($missed -join '; ')
}
finally {
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    Complete-Test 'start-cluster-logic-check'
}
