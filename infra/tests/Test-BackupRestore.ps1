<#
Proves the off-site backup can be restored, end to end, with the real mechanisms and no shortcuts:

  1. notes what the live database holds;
  2. runs the nightly dump job now;
  3. runs Longhorn's nightly upload now, and waits for the backup to be complete in the bucket;
  4. restores that backup FROM THE BUCKET into a new volume in a throwaway namespace;
  5. loads the dump on it into a throwaway PostgreSQL and compares what it holds with step 1.

A backup that has never been restored is a hope, not a backup. This is the check that turns it into one.
It adds one backup to the bucket (it is a real one, and counts towards the seven kept). It removes its
own namespace and storage class afterwards, and never writes to the live database.

    .\Test-BackupRestore.ps1
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$stamp = Get-Date -Format 'HHmmss'
$testNamespace = 'backup-restore-test'
$storageClass = "restore-test-$stamp"
$passagesHash = "md5(string_agg(md5(passages::text), '' order by passages::text))"

# What a database holds, as "NAME value" lines, so the live one and the restored one are compared like for like.
function Read-Lines([string[]] $Lines) {
    $found = @{}
    foreach ($line in $Lines) { if ("$line" -match '^([A-Z0-9_]+) (.+)$') { $found[$Matches[1]] = $Matches[2] } }
    $found
}

function Wait-Until([int] $Seconds, [scriptblock] $Condition) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) { if (& $Condition) { return $true }; Start-Sleep -Seconds 5 }
    $false
}

if (kubectl get namespace $testNamespace --ignore-not-found -o name) {
    Write-Host "The namespace $testNamespace already exists: another run of this test is in progress, or one was interrupted. Nothing was done."
    exit 1
}

try {
    # 1. The live database, asked of its main copy.
    $primary = kubectl get cluster chatbot-db -n chatbot -o jsonpath='{.status.currentPrimary}'
    $sql = "select 'DOCUMENTS ' || count(*) from documents; select 'PASSAGES ' || count(*) from passages; select 'TICKETS ' || count(*) from tickets; select 'PASSAGES_MD5 ' || $passagesHash from passages;"
    # Tickets and documents cannot be rebuilt from anywhere else, so their content is compared too.
    foreach ($table in 'documents', 'tickets') {
        $sql += " select '$($table.ToUpper())_MD5 ' || coalesce(md5(string_agg(md5(${table}::text), '' order by ${table}::text)), 'none') from $table;"
    }
    # Sent on standard input: Windows PowerShell mangles quotes inside arguments to other programs.
    $live = Read-Lines ($sql | kubectl exec -i -n chatbot $primary -c postgres -- psql -U postgres -d chatbot -At -v ON_ERROR_STOP=1 -f -)
    Add-Result 'The live database was read' ($live.Count -eq 6 -and [int] $live.DOCUMENTS -gt 0) "documents $($live.DOCUMENTS), passages $($live.PASSAGES), tickets $($live.TICKETS)"

    # 2. The dump job, exactly as the nightly schedule would run it.
    kubectl create job "dump-test-$stamp" --from=cronjob/database-dump -n chatbot | Out-Null
    $dumped = (kubectl wait --for=condition=complete "job/dump-test-$stamp" -n chatbot --timeout=300s 2>&1) -match 'condition met'
    $dumpLog = @(kubectl logs "job/dump-test-$stamp" -n chatbot 2>&1) -join ' '
    Add-Result 'The dump job completed' ([bool] $dumped) $dumpLog
    $dumpTakenAt = if ($dumpLog -match ' at (\S+Z)') { $Matches[1] } else { '' }
    kubectl delete job "dump-test-$stamp" -n chatbot --wait=true | Out-Null

    # 3. Longhorn's upload, exactly as the nightly schedule would run it.
    $volume = kubectl get pvc database-dump -n chatbot -o jsonpath='{.spec.volumeName}'
    $before = @(kubectl get backups.longhorn.io -n longhorn-system -l "backup-volume=$volume" -o jsonpath='{.items[*].metadata.name}') -split ' ' | Where-Object { $_ }
    kubectl create job "upload-test-$stamp" --from=cronjob/offsite-nightly -n longhorn-system | Out-Null
    $script:backup = $null
    $uploaded = Wait-Until 600 {
        $all = kubectl get backups.longhorn.io -n longhorn-system -l "backup-volume=$volume" -o json | ConvertFrom-Json
        $script:backup = @($all.items | Where-Object { $_.metadata.name -notin $before -and $_.status.state -eq 'Completed' }) | Select-Object -First 1
        [bool] $script:backup
    }
    $url = if ($uploaded) { $script:backup.status.url } else { '' }
    Add-Result 'A new backup of the dump volume is complete in the bucket' $uploaded `
        $(if ($uploaded) { "$($script:backup.metadata.name), $($script:backup.status.size) bytes, $url" } else { 'no completed backup after 10 minutes' })
    kubectl delete job "upload-test-$stamp" -n longhorn-system --wait=false | Out-Null
    if (-not $uploaded) { return }

    # 4. A new volume made from what is in the bucket. The storage class carries the backup's address
    #    and the same encryption settings as the original, since the backup is still encrypted.
    kubectl create namespace $testNamespace | Out-Null
    kubectl label namespace $testNamespace pod-security.kubernetes.io/enforce=restricted | Out-Null
    $class = kubectl get storageclass longhorn-encrypted -o json | ConvertFrom-Json
    $class.metadata = [pscustomobject]@{ name = $storageClass }
    $class.parameters | Add-Member -NotePropertyName fromBackup -NotePropertyValue $url
    $class | ConvertTo-Json -Depth 5 | kubectl apply -f - | Out-Null
    (Get-Content (Join-Path $PSScriptRoot 'restore\restore-pod.yaml') -Raw).Replace('{{STORAGE_CLASS}}', $storageClass) | kubectl apply -f - | Out-Null

    # 5. The pod loads the dump and reports. It ends by itself; "Succeeded" means every step in it worked.
    $finished = Wait-Until 900 { (kubectl get pod restore -n $testNamespace -o jsonpath='{.status.phase}') -in 'Succeeded', 'Failed' }
    $phase = kubectl get pod restore -n $testNamespace -o jsonpath='{.status.phase}'
    $output = @(kubectl logs restore -n $testNamespace 2>&1)
    $restored = Read-Lines $output
    Add-Result 'The backup was restored from the bucket and the dump loaded' ($finished -and $phase -eq 'Succeeded' -and $output -contains 'RESTORE_DONE') `
        "pod $phase; dump taken $($restored.TAKEN_AT), $($restored.DUMP_BYTES) bytes; $(@($output | Select-Object -Last 2) -join ' | ')"
    foreach ($item in 'DOCUMENTS', 'PASSAGES', 'TICKETS') {
        Add-Result "Restored $($item.ToLower()) match the live database" ($restored[$item] -and $restored[$item] -eq $live[$item]) "live $($live[$item]), restored $($restored[$item])"
    }
    # Without this, an old dump restored from the bucket would pass as long as nothing had changed since.
    Add-Result 'The restored dump is the one this run took' ($dumpTakenAt -and $restored.TAKEN_AT -eq $dumpTakenAt) "dump job said $dumpTakenAt, restored file says $($restored.TAKEN_AT)"
    Add-Result 'Restored passages are identical in content, not only in number' ($restored.PASSAGES_MD5 -and $restored.PASSAGES_MD5 -eq $live.PASSAGES_MD5) "live $($live.PASSAGES_MD5), restored $($restored.PASSAGES_MD5)"
    foreach ($item in 'DOCUMENTS_MD5', 'TICKETS_MD5') {
        Add-Result "Restored $($item.Split('_')[0].ToLower()) are identical in content" ($restored[$item] -and $restored[$item] -eq $live[$item]) "live $($live[$item]), restored $($restored[$item])"
    }
    Add-Result 'Search by meaning is available in the restored database' ([bool] $restored.VECTOR) "vector extension $($restored.VECTOR)"
}
finally {
    kubectl delete namespace $testNamespace --ignore-not-found --wait=true 2>$null | Out-Null
    kubectl delete storageclass $storageClass --ignore-not-found 2>$null | Out-Null
    Complete-Test 'backup-restore-check'
}
