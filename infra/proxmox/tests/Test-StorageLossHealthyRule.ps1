<#
Checks the "is everything healthy?" rule of Invoke-StorageLoss.ps1 against the real cluster, read-only,
without running the exercise (which cuts the power to storage-1 and is never run by this test).

Get-Picture and $healthy are taken from Invoke-StorageLoss.ps1 itself (parsed, not copied), so this
tests the code the exercise runs. Get-Picture only reads: kubectl get, "ha-manager status" over SSH,
and one HTTPS request to /readyz. Then the same rule is given pictures with one thing wrong each.

    .\Test-StorageLossHealthyRule.ps1
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $ExerciseScript = (Join-Path $PSScriptRoot 'Invoke-StorageLoss.ps1')
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\..\tests\lib\Results.ps1')
. (Join-Path $PSScriptRoot '..\nodes.ps1')

$ast = [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $ExerciseScript).Path, [ref] $null, [ref] $null)
$getPicture = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-Picture' }, $true)
$healthyAst = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$healthy' }, $true)
Add-Result 'Get-Picture and $healthy were found in the exercise script' ([bool] $getPicture -and [bool] $healthyAst) $ExerciseScript
if (-not ($getPicture -and $healthyAst)) { Complete-Test 'storage-loss-healthy-rule-check' }
. ([scriptblock]::Create($getPicture.Extent.Text))
$healthy = & ([scriptblock]::Create($healthyAst.Right.Extent.Text))

$now = Get-Picture
Write-Host "Picture now: $now"
Add-Result 'The real cluster, healthy now, is judged healthy' (& $healthy $now) $now

# One thing wrong at a time, starting from the real picture.
$vol = [regex]::Match($now, 'Volumes: \d+ healthy').Value
$cases = [ordered]@{
    'A node not Ready'                  = @('3 of 3 nodes Ready', '2 of 3 nodes Ready')
    'Kubernetes not answering'          = @('Kubernetes: 3 of 3 nodes Ready', 'Kubernetes: no answer')
    'A degraded volume'                 = @($vol, 'Volumes: 1 degraded, 5 healthy')
    'A volume of unknown health in use' = @($vol, 'Volumes: 5 healthy, 1 unknown')
    'Storage not answering'             = @($vol, 'Volumes: no answer')
    'Two database copies of three'      = @('copies ready: 3 ', 'copies ready: 2 ')
    'Database not answering'            = @('copies ready: 3 ', 'copies ready: no answer ')
    'Chat not ready'                    = @('readyz: 200', 'readyz: 503')
    'Chat unreachable'                  = @('readyz: 200', 'readyz: 000')
    'A guest not started in Proxmox'    = @('103 started', '103 recovery')
    'Proxmox not answering'             = @('Proxmox guests: 101 started, 102 started, 103 started', 'Proxmox guests: no answer')
}
foreach ($name in $cases.Keys) {
    $from, $to = $cases[$name]
    if (-not $now.Contains($from)) { Add-Result "Judged unhealthy: $name" $false "the real picture does not contain '$from', so this case could not be made"; continue }
    $picture = $now.Replace($from, $to)
    Add-Result "Judged unhealthy: $name" (-not (& $healthy $picture)) $picture
}
Complete-Test 'storage-loss-healthy-rule-check'
