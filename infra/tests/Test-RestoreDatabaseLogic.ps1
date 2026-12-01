<#
Checks the decisions 09-restore-database.ps1 makes, without a cluster: which backup it picks, when it
refuses, and how it judges what was loaded. The real script is run each time, with kubectl answered from
recorded output (restore\Invoke-RestoreWithFakeKubectl.ps1), so nothing here can touch the live database.

The recorded answers are real: the list of backups in the bucket on 2026-11-30 (restore\samples), the
live encrypted storage class, and the restore job's output from the rebuild of 2026-11-29
(notes\evidence\assets\build-all-2026-11-29-2356.txt).

    .\Test-RestoreDatabaseLogic.ps1
    .\Test-RestoreDatabaseLogic.ps1 -RestoreScript <a changed copy>   # to see the checks fail
#>

param(
    [string] $RestoreScript = (Join-Path $PSScriptRoot '..\platform\09-restore-database.ps1')
)

. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$RestoreScript = (Resolve-Path $RestoreScript).Path
$harness  = Join-Path $PSScriptRoot 'restore\Invoke-RestoreWithFakeKubectl.ps1'
$samples  = Join-Path $PSScriptRoot 'restore\samples'
$work     = Join-Path $env:TEMP "restore-logic-$PID"
New-Item -ItemType Directory -Force $work | Out-Null

$liveBackups = Join-Path $samples 'backups-live-2026-11-30.json'
$class       = Join-Path $samples 'storageclass-longhorn-encrypted.json'
$oldVolume   = 'pvc-f045bb03-ecfa-4626-8ef9-218664723f01'
# The job's output on 2026-11-29, as the script read it then.
$goodLog = @('TAKEN_AT 2026-11-29T19:48:59Z', 'DUMP_BYTES 4593072', 'DOCUMENTS 39', 'PASSAGES 859', 'TICKETS 257',
             'DOCUMENTS_MD5 6f25b7c1ff6c14884ff9ba121647c51a', 'PASSAGES_MD5 a1dbcb42229bfb33ebed4e68cb4beefb',
             'TICKETS_MD5 3cd5a10f4518739e946fff921c0e6107', 'RESTORE_DONE')

# Backup lists made from the real one.
$all = Get-Content $liveBackups -Raw | ConvertFrom-Json
$oneVolume = Join-Path $work 'backups-one-volume.json'
@{ items = @($all.items | Where-Object { $_.status.volumeName -eq $oldVolume }) } | ConvertTo-Json -Depth 20 | Out-File $oneVolume -Encoding utf8
# The same, plus two newer backups that must be passed over: one still uploading, one of another claim.
$withDistractors = Join-Path $work 'backups-distractors.json'
$newest = @($all.items | Where-Object { $_.status.volumeName -eq $oldVolume } | Sort-Object { [datetime] $_.status.snapshotCreatedAt })[-1]
$uploading = $newest | ConvertTo-Json -Depth 20 | ConvertFrom-Json
$uploading.metadata.name = 'backup-uploading'; $uploading.status.state = 'InProgress'
$uploading.status.snapshotCreatedAt = '2026-12-01T00:00:00Z'; $uploading.status.url = 's3://fake?backup=backup-uploading'
$otherClaim = $newest | ConvertTo-Json -Depth 20 | ConvertFrom-Json
$otherClaim.metadata.name = 'backup-other-claim'; $otherClaim.status.snapshotCreatedAt = '2026-12-02T00:00:00Z'
$otherClaim.status.url = 's3://fake?backup=backup-other-claim'
$otherClaim.status.labels.KubernetesStatus = $otherClaim.status.labels.KubernetesStatus.Replace('"pvcName":"database-dump"', '"pvcName":"chatbot-db-1"')
# Listed oldest-last, so "take the last in the list" would be wrong.
@{ items = @(@($all.items | Where-Object { $_.status.volumeName -eq $oldVolume } | Sort-Object { [datetime] $_.status.snapshotCreatedAt } -Descending) + $uploading + $otherClaim) } |
    ConvertTo-Json -Depth 20 | Out-File $withDistractors -Encoding utf8

function Invoke-Scenario([string] $Name, [hashtable] $Scenario) {
    $defaults = @{ tables = '0'; backupsFile = $oneVolume; storageClassFile = $class; jobPhase = 'Complete'; logLines = $goodLog }
    foreach ($k in $defaults.Keys) { if (-not $Scenario.ContainsKey($k)) { $Scenario[$k] = $defaults[$k] } }
    $scenarioPath = Join-Path $work "$Name.json"
    $resultPath = Join-Path $work "$Name.result.json"
    $Scenario | ConvertTo-Json -Depth 10 | Out-File $scenarioPath -Encoding utf8
    powershell -NoProfile -ExecutionPolicy Bypass -File $harness -ScenarioPath $scenarioPath -ResultPath $resultPath -RestoreScript $RestoreScript | Out-Null
    $r = Get-Content $resultPath -Raw | ConvertFrom-Json
    $r | Add-Member -NotePropertyName AppliedText -NotePropertyValue (@($r.Applied) -join "`n")
    $r | Add-Member -NotePropertyName Started -NotePropertyValue ([bool] (@($r.Applied) -match 'kind: Job'))
    $r
}
function Get-AppliedBackupUrl($Result) {
    $sc = @($Result.Applied) | Where-Object { $_ -match '"StorageClass"' } | Select-Object -First 1
    if ($sc) { ($sc | ConvertFrom-Json).parameters.fromBackup }
}
function Test-CleanedUp($Result) {
    $c = @($Result.Calls)
    [bool] (($c -match '^delete job restore-database') -and ($c -match '^delete pvc restored-dump') -and ($c -match '^delete storageclass restore-database-'))
}

try {
    # Refusals that must come before anything is created.
    $r = Invoke-Scenario 'not-empty' @{ tables = '3' }
    Add-Result 'A database with tables is refused before anything is created' ($r.Error -match 'already has 3 tables' -and @($r.Applied).Count -eq 0) "error: $($r.Error); applied $(@($r.Applied).Count)"

    $r = Invoke-Scenario 'left-over-job' @{ jobLeftOver = $true }
    Add-Result 'A restore job already there is refused, and nothing is created or deleted' ($r.Error -match 'already running' -and @($r.Applied).Count -eq 0 -and -not ($r.Calls -match '^delete')) "error: $($r.Error)"

    $r = Invoke-Scenario 'two-clusters' @{ backupsFile = $liveBackups }
    $listed = ([regex]::Matches("$($r.Error)", 'backup=backup-[0-9a-f]+')).Value -join ', '
    Add-Result 'The real bucket (backups of two volumes) is refused, nothing created' ($r.Error -match 'from 2 dump volumes' -and @($r.Applied).Count -eq 0) "applied $(@($r.Applied).Count); $(("$($r.Error)" -split "`n")[0])"
    Add-Result 'The refusal lists the newest backup of each volume, and only those' ($listed -eq 'backup=backup-7c2f6ec377cc4b9e, backup=backup-f00c578a502d419d') "listed: $listed"

    $r = Invoke-Scenario 'no-backups' @{ backupsFile = $null }
    Add-Result 'An empty bucket is refused after waiting, nothing created' ($r.Error -match 'No complete backup' -and @($r.Applied).Count -eq 0 -and @($r.Calls -match '^get backups').Count -eq 60) "asked $(@($r.Calls -match '^get backups').Count) times; error: $($r.Error)"

    # Which backup is chosen.
    $r = Invoke-Scenario 'one-volume' @{}
    $url = Get-AppliedBackupUrl $r
    Add-Result 'Backups of one volume: the newest is loaded' ($url -match 'backup=backup-7c2f6ec377cc4b9e&' -and -not $r.Error) "storage class fromBackup: $url; error: $($r.Error)"
    Add-Result 'The storage class keeps the encryption settings and gets its own name' ($r.AppliedText -match '"encrypted":\s*"true"' -and $r.AppliedText -match '"name":\s*"restore-database-\d{6}"' -and $r.AppliedText -match 'storageClassName: "restore-database-\d{6}"') 'checked in what was applied'
    Add-Result 'The job and its volume are removed afterwards' (Test-CleanedUp $r) (@($r.Calls -match '^delete') -join '; ')

    $r = Invoke-Scenario 'distractors' @{ backupsFile = $withDistractors }
    $url = Get-AppliedBackupUrl $r
    Add-Result 'An unfinished backup and another claim''s backup are passed over, whatever the list order' ($url -match 'backup=backup-7c2f6ec377cc4b9e&') "storage class fromBackup: $url; error: $($r.Error)"

    $r = Invoke-Scenario 'given-url' @{ backupUrl = 's3://chosen?backup=backup-chosen'; backupsFile = $liveBackups }
    Add-Result '-BackupUrl is used as given and the bucket is not searched' ((Get-AppliedBackupUrl $r) -eq 's3://chosen?backup=backup-chosen' -and -not ($r.Calls -match '^get backups') -and -not $r.Error) "fromBackup $(Get-AppliedBackupUrl $r); error: $($r.Error)"

    $r = Invoke-Scenario 'given-url-not-empty' @{ backupUrl = 's3://chosen?backup=backup-chosen'; tables = '3' }
    Add-Result '-BackupUrl does not skip the empty-database check' ($r.Error -match 'already has 3 tables' -and @($r.Applied).Count -eq 0) "error: $($r.Error)"

    # How the loaded database is judged.
    $r = Invoke-Scenario 'expect-match-mixed-types' @{ expect = @{ TICKETS = 257; DOCUMENTS = '39'; TICKETS_MD5 = '3cd5a10f4518739e946fff921c0e6107' } }
    Add-Result '-Expect: matching figures pass, numbers and strings alike' (-not $r.Error -and ($r.Printed -match '^Matches what was expected: DOCUMENTS, TICKETS, TICKETS_MD5\.$')) "error: $($r.Error); $(@($r.Printed -match 'Matches') -join '')"

    $r = Invoke-Scenario 'expect-mismatch' @{ expect = @{ TICKETS = 258; PASSAGES = 859 } }
    Add-Result '-Expect: a different figure fails and names it' ($r.Error -match 'TICKETS is 257, expected 258' -and $r.Error -notmatch 'PASSAGES' -and (Test-CleanedUp $r)) "error: $($r.Error)"

    $r = Invoke-Scenario 'expect-missing-key' @{ expect = @{ VECTOR = '0.8.1' } }
    Add-Result '-Expect: a figure the job does not print fails' ($r.Error -match 'VECTOR is , expected 0.8.1') "error: $($r.Error)"

    $r = Invoke-Scenario 'expect-case' @{ expect = @{ TICKETS_MD5 = '3CD5A10F4518739E946FFF921C0E6107' } }
    Add-Result '-Expect: a checksum in capitals is accepted (hex, so same value)' (-not $r.Error) "error: $($r.Error)"

    $emptyLog = $goodLog | ForEach-Object { $_ -replace '^DOCUMENTS 39$', 'DOCUMENTS 0' }
    $r = Invoke-Scenario 'documents-zero' @{ logLines = $emptyLog }
    Add-Result 'A loaded backup with no help pages fails, even without -Expect' ($r.Error -match 'backup held an empty database' -and (Test-CleanedUp $r)) "error: $($r.Error)"

    $r = Invoke-Scenario 'job-failed' @{ jobPhase = 'Failed'; logLines = @('pg_restore: error: could not execute query') }
    Add-Result 'A failed job fails the script and shows the job''s output' ($r.Error -match "job state: 'Failed'" -and ($r.Printed -contains 'pg_restore: error: could not execute query') -and (Test-CleanedUp $r)) "error: $($r.Error)"

    $r = Invoke-Scenario 'no-done-marker' @{ logLines = @($goodLog | Where-Object { $_ -ne 'RESTORE_DONE' }) }
    Add-Result 'A job marked Complete without RESTORE_DONE still fails' ($r.Error -match 'did not finish') "error: $($r.Error)"

    # Leaked to a real cluster would mean the fake was bypassed: every call must have been answered by it.
    Add-Result 'Every kubectl call was answered by the fake (none reached a cluster)' (-not (Get-ChildItem $work -Filter '*.result.json' | ForEach-Object { (Get-Content $_.FullName -Raw | ConvertFrom-Json).Error } | Where-Object { $_ -match 'fake kubectl: no answer' })) 'no unanswered calls'
}
finally {
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    Complete-Test 'restore-database-logic-check'
}
