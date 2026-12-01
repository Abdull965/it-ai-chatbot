<#
Loads the chatbot's database from the off-site backup, onto a cluster that has just been built and has
an empty database. This is the recovery from losing everything on the PC but the scripts and the keys.

Where it belongs in a rebuild: after 06-database.ps1 (the empty database) and 08-backup.ps1 (which tells
Longhorn where the bucket is), and BEFORE 07-chat-service.ps1. 07 creates empty tables, and loading a
dump on top of them stops on "already exists". This script refuses to run if any table is there.
Build-All.ps1 -RestoreDatabase runs the steps in that order.

Which backup: if every backup of the database dump in the bucket comes from one cluster, the newest
is taken. If they come from more than one (each rebuilt cluster keeps its dumps under a new volume
name, and a new cluster's own dumps are of an empty database until it has been restored), the script
lists the newest of each and stops: choose one and pass its address as -BackupUrl (s3://...). It will
not guess, because the newest is not always the right one.

It prints what the restored database holds. With -Expect it checks those figures and fails if they
differ, and it always fails if the restored database has no help pages.

    .\09-restore-database.ps1
#>

param(
    [string] $BackupUrl,
    # What the restored database must hold, by the names this script prints, for example
    # @{ TICKETS = 257; TICKETS_MD5 = '3cd5...' }. Anything different stops the script with an error.
    [hashtable] $Expect = @{},
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
$stamp = Get-Date -Format 'HHmmss'
$storageClass = "restore-database-$stamp"

$primary = kubectl get cluster chatbot-db -n chatbot -o jsonpath='{.status.currentPrimary}'
Assert-Ok 'Finding the main database copy'
$tables = "select count(*) from pg_tables where schemaname = 'public'" |
    kubectl exec -i -n chatbot $primary -c postgres -- psql -U postgres -d chatbot -At -f -
Assert-Ok 'Counting the tables in the database'
# Two restores at once would trip over each other: both use the same job and volume names, and the one
# that fails to start would clear away the other's on its way out.
if (kubectl get job restore-database -n chatbot --ignore-not-found -o name) { throw 'A restore is already running, or one was interrupted (job restore-database exists in namespace chatbot). Nothing was changed. If none is running, delete that job, the claim restored-dump and any storage class named restore-database-*, then run this again.' }
if ("$tables".Trim() -ne '0') { throw "The chatbot database already has $("$tables".Trim()) tables. A restore is only for an empty database; nothing was changed." }

if (-not $BackupUrl) {
    # Longhorn reads the list of backups from the bucket a little after it is told where the bucket is.
    Write-Host 'Looking in the bucket for backups of the database dump ...'
    $ours = @()
    foreach ($attempt in 1..60) {
        $all = kubectl get backups.longhorn.io -n longhorn-system -o json | ConvertFrom-Json
        # A backup remembers which claim its volume belonged to; the dump's claim is chatbot/database-dump.
        $ours = @($all.items | Where-Object {
            $_.status.state -eq 'Completed' -and "$($_.status.labels.KubernetesStatus)" -match '"pvcName":"database-dump"' -and
            "$($_.status.labels.KubernetesStatus)" -match '"namespace":"chatbot"' })
        if ($ours) { break }
        Start-Sleep -Seconds 10
    }
    if (-not $ours) { throw 'No complete backup of the database dump was found in the bucket after ten minutes. Has 08-backup.ps1 been run on this cluster?' }
    # The newest backup from each cluster that has ever written to the bucket.
    $newestEach = @($ours | Group-Object { $_.status.volumeName } | ForEach-Object {
        $_.Group | Sort-Object { [datetime] $_.status.snapshotCreatedAt } | Select-Object -Last 1 })
    if ($newestEach.Count -gt 1) {
        $list = ($newestEach | Sort-Object { [datetime] $_.status.snapshotCreatedAt } | ForEach-Object {
            "  taken $($_.status.snapshotCreatedAt), $($_.status.size) bytes: $($_.status.url)" }) -join "`n"
        throw "The bucket holds database backups from $($newestEach.Count) dump volumes (each rebuilt cluster writes under a new one), and the newest is not always the right one (a new cluster's own dumps are empty until it has been restored). Nothing was changed. Choose one and run again with -BackupUrl '<address>'. The newest from each:`n$list"
    }
    $BackupUrl = $newestEach[0].status.url
    Write-Host "Newest backup: $($newestEach[0].metadata.name), snapshot taken $($newestEach[0].status.snapshotCreatedAt), $($newestEach[0].status.size) bytes."
}
Write-Host "Restoring from $BackupUrl"

try {
    # A volume made from the backup. The class carries the backup's address and the same encryption
    # settings as the original, because the backup is still encrypted with the storage key.
    $class = kubectl get storageclass longhorn-encrypted -o json | ConvertFrom-Json
    Assert-Ok 'Reading the encrypted storage class'
    $class.metadata = [pscustomobject]@{ name = $storageClass }
    $class.parameters | Add-Member -NotePropertyName fromBackup -NotePropertyValue $BackupUrl
    $class | ConvertTo-Json -Depth 5 | kubectl apply -f - | Out-Null
    Assert-Ok 'Creating the storage class for the restored volume'
    (Get-Content (Join-Path $PSScriptRoot 'restore\restore-database.yaml') -Raw).Replace('{{STORAGE_CLASS}}', $storageClass) | kubectl apply -f - | Out-Null
    Assert-Ok 'Starting the restore'

    # The volume is first filled from the bucket, then the job loads the dump. Both are inside this wait.
    $phase = ''
    $deadline = (Get-Date).AddMinutes(20)
    while ((Get-Date) -lt $deadline) {
        $job = kubectl get job restore-database -n chatbot -o json | ConvertFrom-Json
        $phase = @($job.status.conditions | Where-Object { $_.status -eq 'True' -and $_.type -in 'Complete', 'Failed' } | Select-Object -First 1).type
        if ($phase) { break }
        Start-Sleep -Seconds 5
    }
    $output = & { $ErrorActionPreference = 'Continue'; @(kubectl logs job/restore-database -n chatbot 2>$null) }
    $output | ForEach-Object { Write-Host $_ }
    if ($phase -ne 'Complete' -or $output -notcontains 'RESTORE_DONE') {
        throw "The restore did not finish (job state: '$phase'). The load is all or nothing, so the database is still empty; the lines above say why."
    }
    $restored = @{}
    foreach ($line in $output) { if ("$line" -cmatch '^([A-Z0-9_]+) (.+)$') { $restored[$Matches[1]] = $Matches[2] } }
    if ($restored.DOCUMENTS -in $null, '0') {
        throw 'The backup held an empty database, and it has been loaded: the tables now exist with nothing in them. To load another backup, delete and recreate the database (kubectl delete cluster chatbot-db -n chatbot, then 06-database.ps1) and run this again with -BackupUrl.'
    }
    $wrong = @($Expect.Keys | Where-Object { $restored[$_] -ne "$($Expect[$_])" } | ForEach-Object { "$_ is $($restored[$_]), expected $($Expect[$_])" })
    if ($wrong) { throw "The database was loaded, but not with what was expected: $($wrong -join '; ')." }
    if ($Expect.Count) { Write-Host "Matches what was expected: $(@($Expect.Keys | Sort-Object) -join ', ')." }
    Write-Host 'The database was loaded from the off-site backup. Next: 07-chat-service.ps1, which gives each login its rights again.'
}
finally {
    & {
        $ErrorActionPreference = 'Continue'
        kubectl delete job restore-database -n chatbot --ignore-not-found --wait=true 2>$null | Out-Null
        kubectl delete pvc restored-dump -n chatbot --ignore-not-found --wait=true 2>$null | Out-Null
        kubectl delete storageclass $storageClass --ignore-not-found 2>$null | Out-Null
    }
}
