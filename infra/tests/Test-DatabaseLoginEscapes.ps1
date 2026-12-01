<#
Tries to get round each narrow database login's limits in ways Test-DatabaseLogins.ps1 does not: reading
tickets through COPY, subqueries, filters and RETURNING; writing through ON CONFLICT, sequences, large
objects and other databases; taking another role; changing the login's own password; running without
a time limit. Written during testing on 2026-11-29; the checks that failed then are listed in
notes/evidence/2026-11-29.md ("Testing: narrow database logins, run for real and attacked").

Every statement that would change anything runs inside a transaction that is rolled back. Nothing is
printed from a ticket: allowed reads are counted only.

    .\Test-DatabaseLoginEscapes.ps1
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$ns = 'chatbot'
$pod = 'tester-db-escapes'

# Same pod and same way of running SQL as Test-DatabaseLogins.ps1. $Options goes to psql, e.g. '-d postgres'.
function Invoke-As([string] $Prefix, [string] $Sql, [string] $Options = '') {
    $out = $Sql | kubectl exec -i -n $ns $pod -- sh -c "PGUSER=`$${Prefix}_USER PGPASSWORD=`$${Prefix}_PASSWORD psql -XqAt -v ON_ERROR_STOP=1 $Options -f -" 2>&1
    [pscustomobject]@{ Ok = ($LASTEXITCODE -eq 0); Text = (@($out | Where-Object { "$_" -notmatch '^(BEGIN|ROLLBACK)$' }) -join ' ') }
}

# Only the database's own refusal counts, not a typing mistake or a pod that is not ready.
function Add-Refused([string] $Who, [string] $Prefix, [string] $What, [string] $Sql, [string] $Options = '') {
    $result = Invoke-As $Prefix $Sql $Options
    $refused = (-not $result.Ok) -and $result.Text -match 'permission denied|must be owner|pg_hba\.conf rejects|no pg_hba\.conf entry'
    Add-Result "$Who cannot $What" $refused $(if ($result.Ok) { "ALLOWED: $($result.Text)" } else { $result.Text })
}

$logins = @{ WEB = 'chat_web'; STAFF = 'ticket_staff'; BACKUP = 'backup_reader' }
$newTicket = "insert into tickets (reference, category, problem_summary, steps_tried, contact_email) values ('IT-TEST-ESCP', 'wifi', 'escape test', '[]', 'test@example.ac.uk')"

try {
    $secretEnv = foreach ($login in @{ P = 'WEB'; S = 'chatbot-db-chat-web' }, @{ P = 'STAFF'; S = 'chatbot-db-ticket-staff' }, @{ P = 'BACKUP'; S = 'chatbot-db-backup-reader' }) {
        @{ name = "$($login.P)_USER"; valueFrom = @{ secretKeyRef = @{ name = $login.S; key = 'username' } } }
        @{ name = "$($login.P)_PASSWORD"; valueFrom = @{ secretKeyRef = @{ name = $login.S; key = 'password' } } }
    }
    @{
        apiVersion = 'v1'; kind = 'Pod'
        metadata   = @{ name = $pod; namespace = $ns; labels = @{ app = $pod; 'chatbot/db-access' = 'true' } }
        spec       = @{
            restartPolicy = 'Never'; automountServiceAccountToken = $false; enableServiceLinks = $false; terminationGracePeriodSeconds = 1
            securityContext = @{ runAsNonRoot = $true; runAsUser = 26; runAsGroup = 26; seccompProfile = @{ type = 'RuntimeDefault' } }
            containers = @(@{
                name = 'client'; image = 'ghcr.io/cloudnative-pg/postgresql:18.7-system-trixie'; imagePullPolicy = 'IfNotPresent'
                command = @('sleep', '900')
                env = @($secretEnv) + @(
                    @{ name = 'PGHOST'; value = 'chatbot-db-rw.chatbot' }, @{ name = 'PGDATABASE'; value = 'chatbot' },
                    @{ name = 'PGSSLMODE'; value = 'verify-full' }, @{ name = 'PGSSLROOTCERT'; value = '/ca/ca.crt' }, @{ name = 'PGCONNECT_TIMEOUT'; value = '5' })
                volumeMounts = @(@{ name = 'ca'; mountPath = '/ca'; readOnly = $true })
                securityContext = @{ allowPrivilegeEscalation = $false; readOnlyRootFilesystem = $true; capabilities = @{ drop = @('ALL') } }
                resources = @{ requests = @{ cpu = '20m'; memory = '32Mi' }; limits = @{ memory = '128Mi' } }
            })
            volumes = @(@{ name = 'ca'; secret = @{ secretName = 'chatbot-db-ca'; items = @(@{ key = 'ca.crt'; path = 'ca.crt' }) } })
        }
    } | ConvertTo-Json -Depth 10 | kubectl apply -f - | Out-Null
    kubectl wait --for=condition=Ready "pod/$pod" -n $ns --timeout=120s | Out-Null

    foreach ($prefix in 'WEB', 'STAFF', 'BACKUP') {
        $who = $null
        foreach ($attempt in 1..12) { $who = Invoke-As $prefix 'select current_user'; if ($who.Ok) { break }; Start-Sleep -Seconds 3 }
        Add-Result "Login $prefix connects" $who.Ok "connected as: $($who.Text)"
    }

    # Reading a ticket by a side door. chat_web may read closed_at only.
    Add-Refused 'chat_web' WEB 'copy tickets out' 'copy tickets to stdout'
    Add-Refused 'chat_web' WEB 'read an address in a subquery' 'select (select contact_email from tickets limit 1) is null'
    Add-Refused 'chat_web' WEB 'learn addresses by filtering on them' "select count(*) from tickets where contact_email like '%@%'"
    Add-Refused 'chat_web' WEB 'read a ticket in a code block' 'do $$ begin perform contact_email from tickets limit 1; end $$'
    Add-Refused 'chat_web' WEB 'read back the row it adds' "begin; $newTicket returning *; rollback"
    Add-Refused 'chat_web' WEB 'change a ticket through ON CONFLICT' "begin; $newTicket on conflict (reference) do update set category = excluded.category; rollback"
    # The service sets created_at itself (default now()). A login that can choose it can file a ticket
    # dated in the future, which the 90-day clean-up never removes.
    Add-Refused 'chat_web' WEB 'choose a ticket''s creation date' "begin; insert into tickets (reference, created_at, category, problem_summary, steps_tried, contact_email) values ('IT-TEST-ESCP', '2199-01-01', 'wifi', 'escape test', '[]', 'test@example.ac.uk'); rollback"
    Add-Refused 'ticket_staff' STAFF 'add a ticket' "begin; $newTicket; rollback"

    foreach ($prefix in 'WEB', 'STAFF', 'BACKUP') {
        $who = $logins[$prefix]
        Add-Refused $who $prefix 'take the owner''s role' 'set role chatbot'
        Add-Refused $who $prefix 'move a sequence' "begin; select setval('tickets_id_seq', 1); rollback"
        Add-Refused $who $prefix 'create a schema' 'create schema tester_should_not_exist'
        # A login that changes its own password locks out every copy of its program at the next restart.
        # The operator did not put the password back on its own within three minutes when this was tried.
        # PostgreSQL always allows this and offers no way to forbid it, so it is recorded here as a known
        # limit and not as a failing check (decision D-036). If a later version refuses it, this line
        # fails and the limit can come off the list.
        $own = Invoke-As $prefix "begin; alter role current_user password 'not-kept'; rollback"
        Add-Result "KNOWN LIMIT: $who can change its own password (rolled back here)" $own.Ok $own.Text
        # Large objects are stored outside any table, so table rights do not limit them.
        Add-Refused $who $prefix 'store a large object' "begin; select lo_from_bytea(0, 'x'); rollback"
        Add-Refused $who $prefix 'connect to the postgres database' 'select 1' '-d postgres'
        $limit = Invoke-As $prefix 'show statement_timeout'
        Add-Result "$who has a time limit on statements even when it does not set one" ($limit.Ok -and $limit.Text -ne '0') "statement_timeout = $($limit.Text)"
    }

    # pg_read_all_data covers the system catalogue too, including the table of password hashes.
    Add-Refused 'backup_reader' BACKUP 'read password hashes' 'select count(*) from pg_authid'
}
finally {
    kubectl delete pod $pod -n $ns --ignore-not-found --wait=false 2>$null | Out-Null
    Complete-Test 'database-login-escapes-check'
}
