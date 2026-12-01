<#
Used by Test-RestoreDatabaseLogic.ps1. Runs the real 09-restore-database.ps1 once, with kubectl replaced
by a PowerShell function that answers from a recorded scenario, and writes down what the script did:
the error it stopped with (if any), what it printed, every kubectl call and everything it applied.

Run it in a process of its own (the test does): the fake kubectl and Start-Sleep are global functions.
The script is also given a kubeconfig path that does not exist, so that if the fake were ever bypassed,
the real kubectl would have no cluster to reach.
#>

param(
    [Parameter(Mandatory)] [string] $ScenarioPath,
    [Parameter(Mandatory)] [string] $ResultPath,
    [Parameter(Mandatory)] [string] $RestoreScript
)

$scenario = Get-Content $ScenarioPath -Raw | ConvertFrom-Json
$global:FakeScenario = $scenario
$global:FakeCalls = New-Object System.Collections.Generic.List[string]
$global:FakeApplied = New-Object System.Collections.Generic.List[string]

function global:kubectl {
    $line = $args -join ' '
    $stdin = @($input) -join "`n"
    $global:FakeCalls.Add($line)
    $global:LASTEXITCODE = 0
    $s = $global:FakeScenario
    switch -regex ($line) {
        '^get cluster chatbot-db '          { 'chatbot-db-1'; return }
        '^exec .* psql '                    { $s.tables; return }
        '^get backups\.longhorn\.io '       { if ($s.backupsFile) { Get-Content $s.backupsFile -Raw } else { '{"items":[]}' }; return }
        '^get storageclass longhorn-encrypted' { Get-Content $s.storageClassFile -Raw; return }
        '^apply -f -'                       { $global:FakeApplied.Add($stdin); return }
        '^get job restore-database .*-o name' { if ($s.jobLeftOver) { 'job.batch/restore-database' }; return }
        '^get job restore-database '        { (@{ status = @{ conditions = @(@{ type = $s.jobPhase; status = 'True' }) } } | ConvertTo-Json -Depth 5); return }
        '^logs job/restore-database'        { $s.logLines; return }
        '^delete '                          { return }
        default                             { $global:LASTEXITCODE = 1; Write-Error "fake kubectl: no answer recorded for '$line'" }
    }
}
function global:Start-Sleep { }

$params = @{ Kubeconfig = 'C:\does-not-exist\fake-kubeconfig.yaml' }
if ($scenario.backupUrl) { $params.BackupUrl = $scenario.backupUrl }
if ($scenario.expect) {
    $expect = @{}
    # Numbers stay numbers and strings stay strings, so int-versus-string comparisons are really made.
    foreach ($p in $scenario.expect.PSObject.Properties) { $expect[$p.Name] = $p.Value }
    $params.Expect = $expect
}

$printed = New-Object System.Collections.Generic.List[string]
$failure = $null
try { & $RestoreScript @params 6>&1 | ForEach-Object { $printed.Add("$_") } }
catch { $failure = $_.Exception.Message }

[pscustomobject]@{
    Error   = $failure
    Printed = @($printed)
    Calls   = @($global:FakeCalls)
    Applied = @($global:FakeApplied)
} | ConvertTo-Json -Depth 4 | Out-File $ResultPath -Encoding utf8
