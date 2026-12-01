<#
Checks that each database login can do its own job and nothing more, by trying, as that login, over the
network, the way the program that uses it connects.

  chat_web       the public chat service: reads help pages, adds a ticket, counts open tickets;
                 must not read a ticket back, change or delete one, alter help pages, or create anything
  ticket_staff   the staff tool and the 90-day clean-up: reads, closes and deletes tickets;
                 must not touch help pages or create anything
  backup_reader  the nightly dump: reads everything; must not change anything

Every statement that would change data runs inside a transaction that is rolled back, so the live data
is not altered. It also checks that no running program is connected as the database's owner.

    .\Test-DatabaseLogins.ps1
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$ns = 'chatbot'
$pod = 'tester-db-logins'

# Runs SQL as one login. The pod holds the three logins under prefixed names; nothing is printed or copied.
# The SQL goes in on standard input because Windows PowerShell mangles quotes in arguments.
function Invoke-As([string] $Prefix, [string] $Sql) {
    $out = $Sql | kubectl exec -i -n $ns $pod -- sh -c "PGUSER=`$${Prefix}_USER PGPASSWORD=`$${Prefix}_PASSWORD psql -XqAt -v ON_ERROR_STOP=1 -f -" 2>&1
    [pscustomobject]@{ Ok = ($LASTEXITCODE -eq 0); Text = (@($out | Where-Object { "$_" -notmatch '^(BEGIN|ROLLBACK)$' }) -join ' ') }
}

function Add-Allowed([string] $Who, [string] $Prefix, [string] $What, [string] $Sql) {
    $result = Invoke-As $Prefix $Sql
    Add-Result "$Who can $What" $result.Ok $result.Text
}

# A refusal only counts if the database said "permission denied". Any other failure (a typing mistake
# in the statement, the pod not being ready) would otherwise look like the protection working.
function Add-Refused([string] $Who, [string] $Prefix, [string] $What, [string] $Sql) {
    $result = Invoke-As $Prefix $Sql
    Add-Result "$Who cannot $What" ((-not $result.Ok) -and $result.Text -match 'permission denied|must be owner') $(if ($result.Ok) { "ALLOWED: $($result.Text)" } else { $result.Text })
}

$newTicket = "insert into tickets (reference, category, problem_summary, steps_tried, contact_email) values ('IT-TEST-LOGN', 'wifi', 'login test', '[]', 'test@example.ac.uk')"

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
            })
            volumes = @(@{ name = 'ca'; secret = @{ secretName = 'chatbot-db-ca'; items = @(@{ key = 'ca.crt'; path = 'ca.crt' }) } })
        }
    } | ConvertTo-Json -Depth 10 | kubectl apply -f - | Out-Null
    kubectl wait --for=condition=Ready "pod/$pod" -n $ns --timeout=120s | Out-Null

    # A new pod's first connection can be refused for a few seconds. Wait until each login gets through.
    foreach ($prefix in 'WEB', 'STAFF', 'BACKUP') {
        $who = $null
        foreach ($attempt in 1..12) { $who = Invoke-As $prefix 'select current_user'; if ($who.Ok) { break }; Start-Sleep -Seconds 3 }
        Add-Result "Login $prefix connects, encrypted, with the server's certificate checked" $who.Ok "connected as: $($who.Text)"
    }

    # The public chat service.
    Add-Allowed 'chat_web' WEB 'read help pages and passages' 'select (select count(*) from documents) + (select count(*) from passages)'
    Add-Allowed 'chat_web' WEB 'count open tickets' 'select count(*) from tickets where closed_at is null'
    Add-Allowed 'chat_web' WEB 'add a ticket' "begin; $newTicket; rollback"
    Add-Refused 'chat_web' WEB 'add a ticket that is already closed (hidden from the limit on open tickets)' "begin; insert into tickets (reference, category, problem_summary, steps_tried, closed_at) values ('IT-TEST-LOGN', 'wifi', 'login test', '[]', now()); rollback"
    Add-Refused 'chat_web' WEB 'add a ticket with a date of its choosing (out of reach of the 90-day clean-up)' "begin; insert into tickets (reference, category, problem_summary, steps_tried, contact_email, created_at) values ('IT-TEST-LOGN', 'wifi', 'login test', '[]', 'test@example.ac.uk', '2999-01-01'); rollback"
    Add-Refused 'chat_web' WEB 'read a ticket''s contact address' 'select contact_email from tickets limit 1'
    Add-Refused 'chat_web' WEB 'read a ticket''s summary or conversation' 'select problem_summary, conversation from tickets limit 1'
    Add-Refused 'chat_web' WEB 'read a whole ticket row' 'select * from tickets limit 1'
    Add-Refused 'chat_web' WEB 'change a ticket' 'begin; update tickets set category = category; rollback'
    Add-Refused 'chat_web' WEB 'delete tickets' 'begin; delete from tickets; rollback'
    Add-Refused 'chat_web' WEB 'change a help page' "begin; update documents set title = 'x'; rollback"
    Add-Refused 'chat_web' WEB 'delete help pages' 'begin; delete from documents; rollback'
    Add-Refused 'chat_web' WEB 'empty a table' 'begin; truncate passages; rollback'
    Add-Refused 'chat_web' WEB 'create a table' 'create table tester_should_not_exist (n int)'
    Add-Refused 'chat_web' WEB 'drop a table' 'drop table tickets'
    Add-Refused 'chat_web' WEB 'create a temporary table' 'create temporary table tester_scratch (n int)'
    Add-Refused 'chat_web' WEB 'store a file in the database' "select lo_from_bytea(0, 'x')"
    $elsewhere = 'select 1' | kubectl exec -i -n $ns $pod -- sh -c 'PGUSER=$WEB_USER PGPASSWORD=$WEB_PASSWORD PGDATABASE=postgres psql -XqAt -v ON_ERROR_STOP=1 -f -' 2>&1
    Add-Result 'chat_web cannot connect to the server''s other database' ($LASTEXITCODE -ne 0 -and "$elsewhere" -match 'permission denied for database') (@($elsewhere) -join ' ')
    $timeout = Invoke-As WEB 'show statement_timeout'
    Add-Result 'chat_web statements are cut off after 30 seconds even if the service set no limit' ($timeout.Text -eq '30s') "statement_timeout: $($timeout.Text)"

    # Staff and the clean-up job.
    Add-Allowed 'ticket_staff' STAFF 'read tickets in full' 'select count(*) from (select * from tickets) all_columns'
    Add-Allowed 'ticket_staff' STAFF 'close a ticket' 'begin; update tickets set closed_at = now(), contact_email = null, conversation = null where closed_at is null; rollback'
    Add-Allowed 'ticket_staff' STAFF 'delete old tickets' "begin; delete from tickets where created_at < now() - interval '90 days'; rollback"
    Add-Refused 'ticket_staff' STAFF 'rewrite a ticket''s summary, reference or date' "begin; update tickets set problem_summary = 'x', created_at = now(); rollback"
    Add-Refused 'ticket_staff' STAFF 'read help pages' 'select count(*) from documents'
    Add-Refused 'ticket_staff' STAFF 'change help pages' 'begin; delete from passages; rollback'
    Add-Refused 'ticket_staff' STAFF 'create a table' 'create table tester_should_not_exist (n int)'

    # The backup.
    Add-Allowed 'backup_reader' BACKUP 'read every table' 'select (select count(*) from documents) + (select count(*) from passages) + (select count(*) from (select * from tickets) t)'
    Add-Refused 'backup_reader' BACKUP 'add a ticket' "begin; $newTicket; rollback"
    Add-Refused 'backup_reader' BACKUP 'delete tickets' 'begin; delete from tickets; rollback'
    Add-Refused 'backup_reader' BACKUP 'change help pages' "begin; update documents set title = 'x'; rollback"
    Add-Refused 'backup_reader' BACKUP 'create a table' 'create table tester_should_not_exist (n int)'

    # None of the three is more than an ordinary login.
    $primary = kubectl get cluster chatbot-db -n $ns -o jsonpath='{.status.currentPrimary}'
    $flags = "select string_agg(rolname || ':' || (rolsuper or rolcreaterole or rolcreatedb or rolreplication or rolbypassrls)::text, ' ' order by rolname) from pg_roles where rolname in ('chat_web', 'ticket_staff', 'backup_reader')" |
        kubectl exec -i -n $ns $primary -c postgres -- psql -U postgres -d chatbot -At -f -
    Add-Result 'No narrow login holds an administrator flag' ("$flags" -eq 'backup_reader:false chat_web:false ticket_staff:false') "$flags"

    # What is actually connected right now. The chat service's three copies must be there as chat_web,
    # and nothing may be connected as the owner.
    $connected = "select coalesce(string_agg(usename || '=' || n, ' ' order by usename), 'none') from (select usename, count(*) n from pg_stat_activity where datname = 'chatbot' and backend_type = 'client backend' and usename <> 'postgres' group by usename) s" |
        kubectl exec -i -n $ns $primary -c postgres -- psql -U postgres -d chatbot -At -f -
    $asChatWeb = if ("$connected" -match 'chat_web=(\d+)') { [int] $Matches[1] } else { 0 }
    Add-Result 'All three copies of the chat service are connected as chat_web, and nothing as the owner' ($asChatWeb -ge 3 -and "$connected" -notmatch '(^| )chatbot=') "$connected"

    # The limit on open tickets is held by the database itself, whoever asks. Tried as the administrator
    # inside a transaction that is rolled back: fill up to the limit, then one more must be refused.
    $limit = @"
begin;
insert into tickets (reference, category, problem_summary, steps_tried, contact_email)
  select 'IT-FILL-' || n, 'wifi', 'limit test', '[]', 'test@example.ac.uk'
  from generate_series(1, 2000 - (select count(*) from tickets where closed_at is null)::int) n;
insert into tickets (reference, category, problem_summary, steps_tried, contact_email) values ('IT-TEST-LOGN', 'wifi', 'one too many', '[]', 'test@example.ac.uk');
rollback;
"@ | kubectl exec -i -n $ns $primary -c postgres -- psql -U postgres -d chatbot -XqAt -v ON_ERROR_STOP=1 -f - 2>&1
    Add-Result 'The database refuses a ticket beyond 2,000 open ones, whoever sends it' ("$limit" -match 'there are already 2000 open tickets') (@($limit | Where-Object { "$_" -match 'ERROR' }) -join ' ')

    $leftover = 'select count(*) from tickets where reference = ''IT-TEST-LOGN''' | kubectl exec -i -n $ns $primary -c postgres -- psql -U postgres -d chatbot -At -f -
    Add-Result 'The test left no ticket behind' ("$leftover".Trim() -eq '0') "test tickets found: $leftover"
}
finally {
    kubectl delete pod $pod -n $ns --ignore-not-found --wait=false 2>$null | Out-Null
    Complete-Test 'database-logins-check'
}
