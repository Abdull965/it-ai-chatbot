using namespace System.Management.Automation.Language
<#
Shows that the checks in Test-BackupRestore.ps1 can fail, and fail for the right reason, without touching
the bucket or the live database (the live database is only read, as the real test reads it).

The checks are not copied here: they are lifted out of Test-BackupRestore.ps1 with the PowerShell parser
and run as they are, so a change to them is tested. Each scenario feeds them a dump made in a throwaway
namespace of our own, loaded by the real restore-pod.yaml (namespace and storage class swapped):

  different  a valid dump with the live number of documents and passages, one ticket more, different
             passage text and no vector extension. Counts of documents and passages must PASS; tickets,
             passage content and vector must FAIL.
  corrupt    a truncated dump. The restore must FAIL, and so must every comparison.
  unreadable the "live database was read" check given an error message instead of results must FAIL.

The harness FAILs a scenario whose checks do not come out as expected. Point -ScriptUnderTest at a
weakened copy of the test to see the harness itself fail.

    .\Test-BackupRestoreChecksCanFail.ps1
#>

param(
    [string] $ScriptUnderTest = (Join-Path $PSScriptRoot 'Test-BackupRestore.ps1'),
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$harnessResults = $script:results

$ast = [Parser]::ParseFile((Resolve-Path $ScriptUnderTest), [ref] $null, [ref] $null)
foreach ($name in 'Read-Lines', 'Wait-Until') {
    $fn = $ast.Find({ param($n) $n -is [FunctionDefinitionAst] -and $n.Name -eq $name }, $true)
    . ([scriptblock]::Create($fn.Extent.Text))
}
$tryBody = $ast.Find({ param($n) $n -is [TryStatementAst] }, $true).Body.Statements
function Get-StatementIndex([string] $Pattern) {
    for ($i = 0; $i -lt $tryBody.Count; $i++) { if ($tryBody[$i].Extent.Text -match $Pattern) { return $i } }
    throw "No statement matching '$Pattern' in $ScriptUnderTest"
}
function Get-Statements([int] $From, [int] $To) { ($tryBody[$From..$To] | ForEach-Object { $_.Extent.Text }) -join "`n" }

# The checks under test call Add-Result; collect what they decide here, apart from the harness's own results.
$script:checked = @{}
function Add-Result([string] $Check, [bool] $Passed, [string] $Detail) { $script:checked[$Check] = [pscustomobject]@{ Passed = $Passed; Detail = $Detail } }

. ([scriptblock]::Create($ast.Find({ param($n) $n -is [AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$passagesHash' }, $true).Extent.Text))
$liveStart = Get-StatementIndex '^\$primary ='
$liveCheck = Get-StatementIndex "Add-Result 'The live database was read'"
. ([scriptblock]::Create((Get-Statements $liveStart ($liveCheck - 1))))
$liveCheckText = $tryBody[$liveCheck].Extent.Text
$restoreChecks = Get-Statements (Get-StatementIndex '^\$finished =') ($tryBody.Count - 1)
Write-Host "Live: documents $($live.DOCUMENTS), passages $($live.PASSAGES), tickets $($live.TICKETS), md5 $($live.PASSAGES_MD5)"

function Compare-Expected([string] $Scenario, [hashtable] $Expected) {
    foreach ($check in $Expected.Keys) {
        $got = $script:checked[$check]
        $ok = $got -and $got.Passed -eq $Expected[$check]
        $harnessResults.Add([pscustomobject]@{
            Check  = "[$Scenario] $check"
            Result = $(if ($ok) { 'PASS' } else { 'FAIL' })
            Detail = "expected $(if ($Expected[$check]) {'PASS'} else {'FAIL'}), got $(if (-not $got) {'nothing'} elseif ($got.Passed) {'PASS'} else {'FAIL'}): $($got.Detail)"
        })
    }
}

# Makes a dump in a PostgreSQL of its own, on the claim the restore pod will read.
function New-MakerPod([string] $Namespace, [string] $Commands) {
    @"
apiVersion: v1
kind: Pod
metadata: { name: maker, namespace: $Namespace }
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  enableServiceLinks: false
  securityContext: { runAsNonRoot: true, runAsUser: 26, runAsGroup: 26, fsGroup: 26, seccompProfile: { type: RuntimeDefault } }
  containers:
    - name: maker
      image: ghcr.io/cloudnative-pg/postgresql:18.7-system-trixie
      imagePullPolicy: IfNotPresent
      command: ["/bin/sh", "-ec"]
      args:
        - |
          export PATH=/usr/lib/postgresql/18/bin:`$PATH PGHOST=/work PGUSER=postgres
          initdb --pgdata=/work/data --username=postgres --auth=trust > /dev/null
          pg_ctl --pgdata=/work/data --wait --log=/work/server.log --options="-c listen_addresses='' -c unix_socket_directories=/work" start > /dev/null
          createdb chatbot
          psql -d chatbot -v ON_ERROR_STOP=1 -c "create table documents(id int); insert into documents select generate_series(1, $($live.DOCUMENTS));"
          psql -d chatbot -v ON_ERROR_STOP=1 -c "create table passages(id int, body text); insert into passages select g, 'not the live text ' || g from generate_series(1, $($live.PASSAGES)) g;"
          psql -d chatbot -v ON_ERROR_STOP=1 -c "create table tickets(id int); insert into tickets select generate_series(1, $([int] $live.TICKETS + 1));"
          pg_dump --format=custom --no-owner --dbname=chatbot --file=/dump/chatbot.dump
$Commands
          echo 2000-01-01T00:00:00Z > /dump/taken-at.txt
          pg_ctl --pgdata=/work/data --wait stop > /dev/null
          echo MAKER_DONE
      volumeMounts: [{ name: dump, mountPath: /dump }, { name: work, mountPath: /work }, { name: tmp, mountPath: /tmp }]
      securityContext: { allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: { drop: [ALL] } }
      resources: { requests: { cpu: 100m, memory: 256Mi }, limits: { memory: 512Mi } }
  volumes:
    - { name: dump, persistentVolumeClaim: { claimName: restored-dump } }
    - { name: work, emptyDir: {} }
    - { name: tmp, emptyDir: {} }
"@ | kubectl apply -f - | Out-Null
}

function Invoke-Scenario([string] $Scenario, [string] $ExtraCommands, [hashtable] $Expected) {
    $testNamespace = "tester-backup-$Scenario"
    try {
        kubectl create namespace $testNamespace | Out-Null
        kubectl label namespace $testNamespace pod-security.kubernetes.io/enforce=restricted | Out-Null
        $parts = (Get-Content (Join-Path $PSScriptRoot 'restore\restore-pod.yaml') -Raw).Replace('{{STORAGE_CLASS}}', 'longhorn').Replace('namespace: backup-restore-test', "namespace: $testNamespace") -split '(?m)^---\s*$'
        $parts[0] | kubectl apply -f - | Out-Null
        New-MakerPod $testNamespace $ExtraCommands
        $made = Wait-Until 300 { (kubectl get pod maker -n $testNamespace -o jsonpath='{.status.phase}') -in 'Succeeded', 'Failed' }
        $makerLog = @(kubectl logs maker -n $testNamespace 2>&1) -join ' | '
        Write-Host "[$Scenario] maker: $makerLog"
        if (-not $made -or $makerLog -notmatch 'MAKER_DONE') {
            $harnessResults.Add([pscustomobject]@{ Check = "[$Scenario] fake dump made"; Result = 'FAIL'; Detail = $makerLog }); return
        }
        kubectl delete pod maker -n $testNamespace --wait=true | Out-Null
        $parts[1] | kubectl apply -f - | Out-Null
        $script:checked = @{}
        . ([scriptblock]::Create($restoreChecks))
        Write-Host "[$Scenario] restore pod output: $($output -join ' | ')"
        Compare-Expected $Scenario $Expected
    }
    finally {
        kubectl delete namespace $testNamespace --ignore-not-found --wait=true 2>$null | Out-Null
    }
}

$restoredOk = 'The backup was restored from the bucket and the dump loaded'
Invoke-Scenario 'different' '' @{
    $restoredOk                                                       = $true
    'Restored documents match the live database'                      = $true
    'Restored passages match the live database'                       = $true
    'Restored tickets match the live database'                        = $false
    'Restored passages are identical in content, not only in number'  = $false
    'Search by meaning is available in the restored database'         = $false
}
Invoke-Scenario 'corrupt' '          head -c 4000 /dump/chatbot.dump > /tmp/cut && cat /tmp/cut > /dump/chatbot.dump' @{
    $restoredOk                                                       = $false
    'Restored documents match the live database'                      = $false
    'Restored passages are identical in content, not only in number'  = $false
}

# The first check, given what kubectl returns when the database cannot be reached.
$live = Read-Lines @('error: unable to upgrade connection: container not found ("postgres")')
$script:checked = @{}
. ([scriptblock]::Create($liveCheckText))
Compare-Expected 'unreadable' @{ 'The live database was read' = $false }

$script:results = $harnessResults
Complete-Test '2026-11-29-testing-backup-checks-can-fail'

