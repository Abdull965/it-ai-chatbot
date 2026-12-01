<#
Checks the chatbot's database over the network as a program in the cluster reaches it: from a pod in the
chatbot namespace that carries the label the network rules allow, through the chatbot-db-rw address,
with the database OWNER's login from the secret chatbot-db-app. Since 2026-11-29 no running program
uses that login (it creates tables and loads help pages); what the three narrower logins may do is
checked by Test-DatabaseLogins.ps1. "App account" in the check names below means the owner.

Covers what Test-Database.ps1 does not: a real login over the network, what that account may and may
not do, encryption and certificate checking, that an unencrypted login is refused, that pods without the
label (in this namespace or another) cannot reach the database, and an approximate nearest-neighbour
(hnsw) index on 1024-dimension vectors with its query time.

-IncludeFailover also measures what a connected client sees: one small write a second, each on a fresh
connection, while the primary's pod is killed without warning; then it removes one follower and checks a
write still goes through. Each deletion waits for "Cluster in healthy state" before carrying on.
-IncludeRerun runs platform\06-database.ps1 again and checks that nothing changed.

The client pod reads the login straight from the operator's secret; it is never copied or printed.
Everything the test creates is removed at the end.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $TestNamespace = 'tester-dbclient',
    [switch] $IncludeFailover,
    [switch] $IncludeRerun
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$dbNamespace = 'chatbot'
$cluster = 'chatbot-db'
$client = 'tester-db-client'          # the allowed stand-in for the chat service
$unlabelled = 'tester-db-unlabelled'  # same namespace, but without the label the rules look for

function Get-ClusterField([string] $Path) { kubectl get cluster $cluster -n $dbNamespace -o jsonpath="{$Path}" }

# Runs SQL as the application account from the client pod. Extra settings go in as NAME=value pairs.
function Invoke-ClientSql([string] $Sql, [string[]] $Setting = @()) {
    $out = kubectl exec -n $dbNamespace $client -- env @Setting psql -XqAt -v ON_ERROR_STOP=1 -c $Sql 2>&1
    [pscustomobject]@{ Ok = ($LASTEXITCODE -eq 0); Text = (@($out) -join "`n") }
}

# Runs SQL as the database administrator on the current primary (for checks the app account cannot make).
function Invoke-AdminSql([string] $Sql) {
    kubectl exec -n $dbNamespace (Get-ClusterField '.status.currentPrimary') -c postgres -- psql -U postgres -d chatbot -XqAt -c $Sql 2>&1
}

# Waits until the cluster reports three ready copies and a healthy state again.
function Wait-Healthy([int] $TimeoutSeconds = 300) {
    $watch = [Diagnostics.Stopwatch]::StartNew()
    do {
        Start-Sleep -Seconds 2
        $healthy = (Get-ClusterField '.status.phase') -eq 'Cluster in healthy state' -and (Get-ClusterField '.status.readyInstances') -eq '3'
    } until ($healthy -or $watch.Elapsed.TotalSeconds -gt $TimeoutSeconds)
    $healthy
}

function New-ClientPod {
    $image = kubectl get cluster $cluster -n $dbNamespace -o jsonpath='{.spec.imageName}'
    (Get-Content (Join-Path $PSScriptRoot 'database-client.yaml') -Raw) -replace '__IMAGE__', $image | kubectl apply -f - | Out-Null
    # Two pods that must NOT get in: one beside the database without the label, one in another namespace.
    kubectl create namespace $TestNamespace --dry-run=client -o yaml | kubectl apply -f - | Out-Null
    # Given as a definition, not "kubectl run": the namespace refuses a pod that does not give up its rights.
    @"
apiVersion: v1
kind: Pod
metadata: { name: $unlabelled, namespace: $dbNamespace }
spec:
  restartPolicy: Never
  terminationGracePeriodSeconds: 1
  securityContext: { runAsNonRoot: true, runAsUser: 26, runAsGroup: 26, seccompProfile: { type: RuntimeDefault } }
  containers:
    - name: $unlabelled
      image: $image
      command: [sleep, infinity]
      securityContext: { allowPrivilegeEscalation: false, capabilities: { drop: [ALL] } }
"@ | kubectl apply -f - | Out-Null
    kubectl run outsider -n $TestNamespace --image=$image --restart=Never --command -- sleep infinity | Out-Null
    kubectl wait --for=condition=Ready "pod/$client" "pod/$unlabelled" -n $dbNamespace --timeout=180s | Out-Null
    kubectl wait --for=condition=Ready pod/outsider -n $TestNamespace --timeout=180s | Out-Null
}

# True if the named pod can open a connection to the database's port at all.
function Test-CanReachDatabase([string] $Namespace, [string] $Pod) {
    kubectl exec -n $Namespace $Pod -- timeout 4 bash -c 'exec 3<>/dev/tcp/chatbot-db-rw.chatbot.svc/5432' 2>&1 | Out-Null
    $LASTEXITCODE -eq 0
}

function Test-Access {
    $who = Invoke-ClientSql 'select current_user'
    Add-Result 'App login works via chatbot-db-rw from an allowed pod, certificate verified' ($who.Ok -and $who.Text -eq 'chatbot') "sslmode=verify-full, user: $($who.Text)"

    $ssl = Invoke-ClientSql 'select ssl::text || $$ $$ || version from pg_stat_ssl where pid = pg_backend_pid()'
    Add-Result 'Application connection is encrypted' ($ssl.Ok -and $ssl.Text -like 'true TLS*') $ssl.Text

    $plain = Invoke-ClientSql 'select ssl::text from pg_stat_ssl where pid = pg_backend_pid()' @('PGSSLMODE=disable')
    Add-Result 'Unencrypted login is refused' (-not $plain.Ok) $(if ($plain.Ok) { "accepted, ssl = $($plain.Text)" } else { ($plain.Text -split "`n")[0] })

    $wrong = Invoke-ClientSql 'select 1' @('PGPASSWORD=not-the-password')
    Add-Result 'Wrong password is refused' ((-not $wrong.Ok) -and $wrong.Text -match 'password authentication failed') (($wrong.Text -split "`n")[0])

    # The allowed pod must get through, or "the others are blocked" would prove nothing.
    Add-Result 'Database port open to the allowed pod' (Test-CanReachDatabase $dbNamespace $client) "pod $client, label chatbot/db-access=true"
    Add-Result 'Database port closed to a pod in another namespace' (-not (Test-CanReachDatabase $TestNamespace 'outsider')) "pod outsider in $TestNamespace"
    Add-Result 'Database port closed to an unlabelled pod in the same namespace' (-not (Test-CanReachDatabase $dbNamespace $unlabelled)) "pod $unlabelled in $dbNamespace"
}

function Test-Privileges {
    $table = Invoke-ClientSql 'create table tester_rights (id int, embedding vector(3)); insert into tester_rights values (1, $$[1,2,3]$$); select count(*) from tester_rights'
    Add-Result 'App account can create a table with a vector column and write to it' ($table.Ok -and $table.Text -eq '1') $table.Text

    $badDims = Invoke-ClientSql 'insert into tester_rights values (2, $$[1,2]$$)'
    Add-Result 'Vector of the wrong size is rejected' ((-not $badDims.Ok) -and $badDims.Text -match 'expected 3 dimensions') (($badDims.Text -split "`n")[0])

    $flags = Invoke-ClientSql 'select rolsuper::text || $$,$$ || rolcreaterole::text || $$,$$ || rolcreatedb::text || $$,$$ || rolreplication::text || $$,$$ || rolbypassrls::text from pg_roles where rolname = current_user'
    Add-Result 'App account holds no administrator flags' ($flags.Text -eq 'false,false,false,false,false') "super,createrole,createdb,replication,bypassrls = $($flags.Text)"

    $denied = foreach ($sql in 'create role tester_intruder', 'alter system set work_mem = $$8MB$$', 'select pg_read_file($$/etc/passwd$$)', 'create extension if not exists pg_stat_statements') {
        $r = Invoke-ClientSql $sql
        if ($r.Ok) { $sql }
    }
    Add-Result 'App account cannot create roles, change settings, read server files or add extensions' (@($denied).Count -eq 0) $(if ($denied) { "allowed: $($denied -join '; ')" } else { 'all four refused' })
    Invoke-ClientSql 'drop table if exists tester_rights' | Out-Null
}

# A few thousand random 1024-dimension vectors, an hnsw index, and how well and how fast it answers.
function Test-VectorIndex([int] $Rows = 3000) {
    $fill = Invoke-ClientSql ("create table tester_vec (id int primary key, embedding vector(1024)); " +
        "insert into tester_vec select g, (select array_agg(random()::real) from generate_series(1, 1024) where g > 0)::vector(1024) from generate_series(1, $Rows) g; " +
        'create table tester_query as select (select array_agg(random()::real) from generate_series(1, 1024))::vector(1024) as q; select count(*) from tester_vec')
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $index = Invoke-ClientSql 'create index tester_vec_hnsw on tester_vec using hnsw (embedding vector_cosine_ops)'
    $build = $watch.Elapsed.TotalSeconds
    Add-Result "hnsw index builds on $Rows vectors of 1024 dimensions" ($fill.Ok -and $fill.Text -eq "$Rows" -and $index.Ok) ("rows: {0}; build {1:N1} s including about 0.5 s of kubectl overhead {2}" -f $fill.Text, $build, $(if (-not $index.Ok) { $index.Text }))

    $nearest = 'select id, embedding <=> (select q from tester_query) as d from tester_vec order by d limit 10'
    $top10 = "select string_agg(id::text, `$`$,`$`$ order by d, id) from ($nearest) s"
    $plan = Invoke-ClientSql "explain (analyze) $nearest"
    $ms = if ($plan.Text -match 'Execution Time: ([\d.]+) ms') { [double] $Matches[1] } else { -1 }
    Add-Result 'Nearest-neighbour query uses the hnsw index' ($plan.Text -match 'Index Scan using tester_vec_hnsw') ("execution time {0} ms" -f $ms)

    # Uniform random vectors are the hardest case for an approximate index (every point is nearly equally
    # far away), so recall at the default search width (ef_search 40) is reported, and judged at a wider one.
    $exact = (Invoke-ClientSql $top10 @('PGOPTIONS=-c enable_indexscan=off')).Text -split ','
    $recall = foreach ($width in 40, 400) {
        $approx = (Invoke-ClientSql $top10 @("PGOPTIONS=-c hnsw.ef_search=$width")).Text -split ','
        [pscustomobject]@{ Width = $width; Shared = @($approx | Where-Object { $exact -contains $_ }).Count }
    }
    Add-Result 'Index answers match an exact search (at least 8 of the top 10 at ef_search 400)' ($exact.Count -eq 10 -and $recall[1].Shared -ge 8) `
        ("shared with exact top 10: {0} at ef_search 40, {1} at ef_search 400" -f $recall[0].Shared, $recall[1].Shared)
    Invoke-ClientSql 'drop table if exists tester_vec, tester_query' | Out-Null
}

# Starts the pod's write loop, deletes the primary, and reads back what the client saw.
function Test-ClientDuringFailover {
    Invoke-ClientSql 'create table tester_probe (seq int primary key, at timestamptz default now())' | Out-Null
    kubectl exec -n $dbNamespace $client -- touch /tmp/start | Out-Null
    Start-Sleep -Seconds 10
    $old = Get-ClusterField '.status.currentPrimary'
    # Killed outright, with no chance to shut down tidily: closer to a crash than a polite stop.
    kubectl delete pod $old -n $dbNamespace --grace-period=0 --force --wait=false 2>&1 | Out-Null
    do { Start-Sleep -Seconds 1 } while ((Get-ClusterField '.status.currentPrimary') -eq $old)
    $healthy = Wait-Healthy
    Start-Sleep -Seconds 10
    kubectl exec -n $dbNamespace $client -- touch /tmp/stop | Out-Null
    Start-Sleep -Seconds 3

    $log = @(kubectl exec -n $dbNamespace $client -- cat /tmp/writes.log) | ForEach-Object {
        $t, $state, $seq, $msg = $_ -split ' ', 4
        [pscustomobject]@{ At = [double] $t; Ok = ($state -eq 'ok'); Seq = [int] $seq; Message = $msg }
    }
    $fails = @($log | Where-Object { -not $_.Ok })
    $window = 0
    if ($fails) {
        $resumed = $log | Where-Object { $_.Ok -and $_.At -gt $fails[-1].At } | Select-Object -First 1
        $window = $(if ($resumed) { $resumed.At - $fails[0].At } else { -1 })
    }
    $stored = (Invoke-ClientSql 'select string_agg(seq::text, $$,$$) from tester_probe').Text -split ','
    $lost = @($log | Where-Object { $_.Ok -and $stored -notcontains "$($_.Seq)" })
    $new = Get-ClusterField '.status.currentPrimary'
    $detail = "{0} writes, {1} failed, writes interrupted for {2:N1} s; primary {3} -> {4}; first error: {5}" -f $log.Count, $fails.Count, $window, $old, $new, $(if ($fails) { $fails[0].Message })
    Add-Result 'Client writes resume within 60 s of losing the primary' ($log.Count -gt 20 -and $window -ge 0 -and $window -lt 60 -and $log[-1].Ok) $detail
    Add-Result 'No acknowledged write lost in the takeover' ($log.Count -gt 20 -and $lost.Count -eq 0) ("{0} acknowledged, {1} stored, {2} acknowledged but missing" -f @($log | Where-Object Ok).Count, $stored.Count, $lost.Count)
    Add-Result 'Back to three healthy copies after the takeover' $healthy (Get-ClusterField '.status.phase')
}

# With one follower gone, quorum "any 1" still has the other, so a write must go straight through.
function Test-WriteWithOneFollowerGone {
    $primary = Get-ClusterField '.status.currentPrimary'
    $pods = (kubectl get pods -n $dbNamespace -l "cnpg.io/cluster=$cluster" -o jsonpath='{.items[*].metadata.name}') -split ' '
    $follower = $pods | Where-Object { $_ -and $_ -ne $primary } | Select-Object -First 1
    kubectl delete pod $follower -n $dbNamespace --wait=false | Out-Null
    $watch = [Diagnostics.Stopwatch]::StartNew()
    do { Start-Sleep -Milliseconds 500; $attached = Invoke-AdminSql 'select count(*) from pg_stat_replication' }
    until ("$attached" -eq '1' -or $watch.Elapsed.TotalSeconds -gt 60)
    $watch.Restart()
    $write = Invoke-ClientSql 'insert into tester_probe (seq) values (-1) returning seq' @('PGOPTIONS=-c statement_timeout=10000')
    Add-Result 'A write succeeds while one follower is gone' ("$attached" -eq '1' -and $write.Ok -and $write.Text -eq '-1') ("followers attached at the time: {0}; write took {1:N2} s including kubectl" -f $attached, $watch.Elapsed.TotalSeconds)
    Add-Result 'Back to three healthy copies after losing a follower' (Wait-Healthy) "deleted $follower"
}

function Test-Rerun {
    $snapshot = { @((Get-ClusterField '.metadata.generation'), (kubectl get pods -n $dbNamespace -l "cnpg.io/cluster=$cluster" -o jsonpath='{.items[*].metadata.uid}'), (Get-ClusterField '.status.currentPrimary')) -join '|' }
    $before = & $snapshot
    & (Join-Path $PSScriptRoot '..\platform\06-database.ps1') -Kubeconfig $Kubeconfig | Out-Null
    $ran = $?
    $after = & $snapshot
    Add-Result 'Re-running 06-database.ps1 changes nothing (generation, pods, primary)' ($ran -and $before -eq $after) $(if ($before -eq $after) { 'unchanged' } else { "before $before / after $after" })
}

try {
    New-ClientPod
    Test-Access
    Test-Privileges
    Test-VectorIndex
    if ($IncludeFailover) { Test-ClientDuringFailover; Test-WriteWithOneFollowerGone }
    if ($IncludeRerun) { Test-Rerun }
}
finally {
    Invoke-AdminSql 'drop table if exists tester_probe, tester_vec, tester_query, tester_rights' | Out-Null
    kubectl delete pod $client $unlabelled -n $dbNamespace --ignore-not-found --grace-period=1 --wait=true | Out-Null
    kubectl delete namespace $TestNamespace --ignore-not-found --wait=true | Out-Null
}

Complete-Test 'database-client-check'
