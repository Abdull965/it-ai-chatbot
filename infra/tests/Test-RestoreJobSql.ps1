<#
Runs the restore job's own shell script (infra\platform\restore\restore-database.yaml) against a
throwaway PostgreSQL set up like the live one, in a namespace of this test's own, and checks the two
claims the restore rests on:

  - the database owner, who is not an administrator, can load the dump into an empty database that
    already has pgvector, once the extension's entries are left out;
  - a load that fails part way leaves the database with no tables (it is one transaction), so the
    restore can simply be run again.

Never touches the live database: the pod has no network address for it and no password. The
namespace is removed at the end.

    .\Test-RestoreJobSql.ps1
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    # A changed copy of the job file, to see the checks fail.
    [string] $JobFile = (Join-Path $PSScriptRoot '..\platform\restore\restore-database.yaml')
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$namespace = 'tester-restore-sql'
$work = Join-Path $env:TEMP "restore-sql-$PID"

if (kubectl get namespace $namespace --ignore-not-found -o name) {
    Write-Host "The namespace $namespace already exists: another run is in progress, or one was interrupted. Nothing was done."
    exit 1
}

# The job's script, exactly as written in the job file (the block under "args: - |", indentation removed).
$lines = Get-Content $JobFile
$start = [array]::IndexOf($lines, ($lines | Where-Object { $_ -match '^\s+args:\s*$' } | Select-Object -First 1)) + 2
$end = $start; while ($end -lt $lines.Count -and $lines[$end] -notmatch '^\s{10}env:\s*$') { $end++ }
$indent = ($lines[$start] -replace '^(\s*).*', '$1').Length
$script = ($lines[$start..($end - 1)] | ForEach-Object { if ($_.Length -ge $indent) { $_.Substring($indent) } else { $_.TrimStart() } }) -join "`n"

try {
    New-Item -ItemType Directory -Force $work | Out-Null
    [IO.File]::WriteAllText((Join-Path $work 'restore.sh'), $script + "`n")
    Add-Result 'The job''s script was read from the job file' ($script -match 'pg_restore --no-owner' -and $script -match 'RESTORE_DONE') "$(($script -split "`n").Count) lines"

    kubectl create namespace $namespace | Out-Null
    kubectl label namespace $namespace pod-security.kubernetes.io/enforce=restricted | Out-Null
    kubectl create configmap restore-job-script -n $namespace --from-file="restore.sh=$(Join-Path $work 'restore.sh')" | Out-Null
    $schema = Join-Path $PSScriptRoot '..\..\services\chat\src\chat'
    kubectl create configmap chat-schema -n $namespace --from-file="knowledge.sql=$schema\knowledge\schema.sql" --from-file="tickets.sql=$schema\tickets\schema.sql" | Out-Null
    (Get-Content (Join-Path $PSScriptRoot 'restore\restore-job-sql-pod.yaml') -Raw).Replace('{{NAMESPACE}}', $namespace) | kubectl apply -f - | Out-Null

    $deadline = (Get-Date).AddMinutes(5)
    do { Start-Sleep -Seconds 5; $phase = kubectl get pod restore-sql -n $namespace -o jsonpath='{.status.phase}' } while ($phase -notin 'Succeeded', 'Failed' -and (Get-Date) -lt $deadline)
    $output = @(& { $ErrorActionPreference = 'Continue'; kubectl logs restore-sql -n $namespace 2>$null })
    $output | ForEach-Object { Write-Host $_ }
    $output | Out-File (Join-Path $PSScriptRoot "..\..\notes\evidence\assets\restore-job-sql-output-$(Get-Date -Format 'yyyy-MM-dd-HHmmss').txt") -Encoding utf8
    Add-Result 'The test pod ran to the end' ($phase -eq 'Succeeded' -and $output -contains 'SQL_TEST_DONE') "pod $phase"

    function Get-Case([string] $Name) { $l = $output | Where-Object { $_ -match "^CASE $Name " } | Select-Object -First 1; if ("$l" -match 'exit=(\d+) tables=(\d+)') { @{ Exit = [int] $Matches[1]; Tables = [int] $Matches[2]; Line = $l } } else { @{ Exit = -1; Tables = -1; Line = 'missing' } } }
    $good = Get-Case 'good'
    Add-Result 'The owner (not an administrator) loads the dump into a database that already has pgvector' ($good.Exit -eq 0 -and $good.Tables -eq 3 -and ($output -contains '  good: RESTORE_DONE')) $good.Line
    Add-Result 'The job reports what was loaded' (($output -contains '  good: DOCUMENTS 2') -and ($output -contains '  good: PASSAGES 2') -and ($output -contains '  good: TICKETS 1')) (@($output -match '^  good: (DOCUMENTS|PASSAGES|TICKETS) ') -join '; ')
    $ext = $output | Where-Object { $_ -match '^LIST_EXTENSION_LINES (\d+)' } | ForEach-Object { [int] $Matches[1] }
    Add-Result 'The dump does name the extension (so the filter has something to remove)' ($ext -ge 1) "lines with ' EXTENSION ' in the dump's list: $ext"

    $typemissing = Get-Case 'typemissing'
    Add-Result 'A load that fails while making tables leaves no tables and no function' ($typemissing.Exit -ne 0 -and $typemissing.Tables -eq 0 -and $typemissing.Line -match 'functions=0') $typemissing.Line
    $truncated = Get-Case 'truncated'
    Add-Result 'A load that fails part way (dump cut short) leaves no tables' ($truncated.Exit -ne 0 -and $truncated.Tables -eq 0) $truncated.Line
    $unfiltered = Get-Case 'unfiltered'
    Add-Result 'Control: without leaving the extension out, the owner''s load fails (the filter is needed)' ($unfiltered.Exit -ne 0 -and $unfiltered.Tables -eq 0) "$($unfiltered.Line) | $(@($output -match '^  unfiltered: ') -join ' ')"
    $again = @($output -match '^CASE good ')[1]
    Add-Result 'Running the job again on the filled database fails and changes nothing' ("$again" -match 'exit=[1-9]' -and "$again" -match 'tables=3') "second run: $again"
}
finally {
    kubectl delete namespace $namespace --ignore-not-found --wait=true 2>$null | Out-Null
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    Add-Result 'The test namespace was removed' (-not (kubectl get namespace $namespace --ignore-not-found -o name)) $namespace
    Complete-Test 'restore-job-sql-check'
}
