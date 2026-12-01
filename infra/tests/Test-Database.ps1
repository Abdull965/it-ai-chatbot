<#
Checks the chatbot's database from the inside: three healthy copies on three nodes, encrypted on disk,
search by distance working, and changes reaching the followers.

It looks at the database as its administrator. What an application sees over the network (login,
encryption in transit, who may connect, and what happens when the primary is lost) is covered by
Test-DatabaseClient.ps1.

Everything it writes goes into a scratch table of its own, which it removes afterwards.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $Namespace  = 'chatbot',
    [string] $Cluster    = 'chatbot-db'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

# Runs one SQL statement on a named copy, as the administrator, and returns what it prints.
function Invoke-Sql([string] $Pod, [string] $Sql) {
    kubectl exec -n $Namespace $Pod -c postgres -- psql -U postgres -d chatbot -v ON_ERROR_STOP=1 -Atc $Sql 2>&1
}

$primary = kubectl get cluster $Cluster -n $Namespace -o jsonpath='{.status.currentPrimary}'
try {
    # 1. Three copies, all ready, one per node.
    $pods = kubectl get pods -n $Namespace -l "cnpg.io/cluster=$Cluster" -o custom-columns='N:.metadata.name,R:.status.containerStatuses[0].ready,H:.spec.nodeName' --no-headers |
        ForEach-Object { $n, $r, $h = $_ -split '\s+'; [pscustomobject]@{ Name = $n; Ready = ($r -eq 'true'); Node = $h } }
    $nodes = @($pods | Where-Object Ready | ForEach-Object Node | Sort-Object -Unique)
    Add-Result 'Three ready database copies, one per node' (@($pods).Count -eq 3 -and $nodes.Count -eq 3) "ready on: $($nodes -join ', ')"

    # The operator promotes a new main copy when the old one's node dies, so it must not be able to die
    # with it: two ready copies on two nodes. With one copy the chatbot once went 3 min 44 s without answers.
    $operatorNodes = @(kubectl get pods -n cnpg-system -l app.kubernetes.io/name=cloudnative-pg -o custom-columns='R:.status.containerStatuses[0].ready,H:.spec.nodeName' --no-headers |
        Where-Object { $_ -match '^true\s+(\S+)' } | ForEach-Object { $Matches[1] })
    Add-Result 'Two ready copies of the database operator, on different nodes' ($operatorNodes.Count -ge 2 -and @($operatorNodes | Sort-Object -Unique).Count -eq $operatorNodes.Count) "ready on: $($operatorNodes -join ', ')"

    # 2. Every copy's volume is encrypted on disk. Asked of the storage layer itself, not just the label on the claim.
    $volumes = kubectl get pvc -n $Namespace -l "cnpg.io/cluster=$Cluster" -o jsonpath='{.items[*].spec.volumeName}'
    $encrypted = foreach ($volume in "$volumes" -split ' ' | Where-Object { $_ }) {
        kubectl get volumes.longhorn.io $volume -n longhorn-system -o jsonpath='{.spec.encrypted}'
    }
    Add-Result 'Every database volume is encrypted on disk' (@($encrypted).Count -eq 3 -and -not (@($encrypted) -ne 'true')) "encrypted flags: $($encrypted -join ', ')"

    # 3. Both followers are attached to the primary and confirm changes with it.
    $followers = @(Invoke-Sql $primary "select application_name || ':' || sync_state from pg_stat_replication order by 1")
    Add-Result 'Both followers attached and confirming changes' ($followers.Count -eq 2 -and -not ($followers -notmatch ':(quorum|sync)$')) ($followers -join ', ')

    # 4. Ordering by distance, which search by meaning is built on: the stored point nearest the query comes first.
    $nearest = Invoke-Sql $primary @"
drop table if exists platform_check;
create table platform_check (label text, position vector(3));
insert into platform_check values ('far', '[9,9,9]'), ('near', '[1,1,1]'), ('middle', '[4,4,4]');
select label from platform_check order by position <-> '[1,1,2]' limit 1;
"@
    Add-Result 'Ordering by distance returns the nearest item' (($nearest | Select-Object -Last 1) -eq 'near') "nearest: $($nearest | Select-Object -Last 1)"

    # 5. What was written on the primary can be read on each follower. Only one follower has to confirm a
    # change before it counts as saved, so the other may be a moment behind: allow it a few seconds.
    foreach ($pod in $pods.Name | Where-Object { $_ -ne $primary }) {
        $deadline = (Get-Date).AddSeconds(10)
        do { $count = Invoke-Sql $pod 'select count(*) from platform_check' } while ("$count" -ne '3' -and (Get-Date) -lt $deadline -and -not (Start-Sleep -Milliseconds 500))
        Add-Result "Change visible on follower $pod" ("$count" -eq '3') "rows seen: $count"
    }

    # 6. A follower must refuse changes: only the primary may write.
    $refused = Invoke-Sql ($pods.Name | Where-Object { $_ -ne $primary } | Select-Object -First 1) "insert into platform_check values ('x', '[0,0,0]')"
    Add-Result 'A follower refuses changes' ("$refused" -match 'read-only') (("$refused" -split "`n")[0])

    # 7. The server is told to refuse unencrypted connections. (That it really does is tested over the network
    # in Test-DatabaseClient.ps1; this catches the setting being dropped from the definition.)
    $rule = Invoke-Sql $primary "select count(*) from pg_hba_file_rules where type = 'hostnossl' and auth_method = 'reject'"
    Add-Result 'Server is set to reject unencrypted connections' ("$rule" -match '^\d+$' -and [int]"$rule" -ge 1) "matching rules: $rule"

    # 8. A copy that has just stopped being the main one signs in to the "postgres" database on the new
    # main copy before it rejoins. On 2026-12-01 a hardening step had taken that right away from every
    # login, this one included, and after a takeover the old main copy never came back.
    $mayRejoin = Invoke-Sql $primary "select has_database_privilege('streaming_replica', 'postgres', 'CONNECT')"
    Add-Result 'A copy can sign in to rejoin after a takeover' ("$mayRejoin" -eq 't') "streaming_replica may connect to postgres: $mayRejoin"
}
finally {
    Invoke-Sql $primary 'drop table if exists platform_check' | Out-Null
}

Complete-Test 'database-check'
