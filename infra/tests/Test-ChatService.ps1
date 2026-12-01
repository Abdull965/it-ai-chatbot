<#
Checks the chat service as it runs inside the cluster, from the outside in: three copies on three
nodes, the page and API over HTTPS with our certificate, a ticket stored and found again, the daily
clean-up job, and the locks around it (not root, read-only, no Kubernetes credentials, reachable only
through the entry point, able to connect to the database but not elsewhere, the database's
certificate checked, limited at the entry point).

Creates one ticket marked as a test and closes it, one short-lived probe pod and one run of the
clean-up job, and removes the pod and the job afterwards. The closed test ticket stays until it is
90 days old.

With -RequireAnswers a question must get a real answer; without it, "not available" is accepted,
because the AI model on the PC is only reachable after host\01-open-model-to-cluster.ps1 has been run.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $CaCert     = "$HOME\.eam\eam-ca.crt",
    [string] $EntryIp    = '10.50.0.200',
    [string] $SiteName   = 'chat.eam.test',
    [switch] $RequireAnswers
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$ns = 'chatbot'
$site = @('--ssl-no-revoke', '--cacert', $CaCert, '--resolve', "${SiteName}:443:$EntryIp", '-s')

# Sends JSON to the site and returns the status code and the body.
function Send-Json([string] $Path, [string] $Json, [int] $MaxSeconds) {
    $file = Join-Path $env:TEMP "chat-check-$PID.json"
    [IO.File]::WriteAllText($file, $Json)
    try {
        $out = curl.exe @site --max-time $MaxSeconds -w "`n%{http_code}" -H 'Content-Type: application/json' --data-binary "@$file" "https://$SiteName$Path"
        $lines = @("$($out -join "`n")" -split "`n")
        [pscustomobject]@{ Code = $lines[-1]; Body = ($lines[0..($lines.Count - 2)] -join "`n") }
    } finally { Remove-Item $file -ErrorAction SilentlyContinue }
}

# 1. Three copies, each ready, each on a different node.
$pods = @(kubectl get pods -n $ns -l app=chat -o json | ConvertFrom-Json).items
$ready = @($pods | Where-Object { ($_.status.conditions | Where-Object type -eq 'Ready').status -eq 'True' })
$nodes = @($ready.spec.nodeName | Sort-Object -Unique)
Add-Result 'Three copies are ready, one on each node' ($ready.Count -eq 3 -and $nodes.Count -eq 3) "ready: $($ready.Count), nodes: $($nodes -join ', ')"
if (-not $ready) { Complete-Test 'chat-service-check' }      # every check below needs a running copy to ask
$pod = $ready[0].metadata.name

# Runs a few lines of Python inside a running copy and returns what they print.
function Invoke-InCopy([string] $Python) { "$(kubectl exec -n $ns $pod -- python -c $Python 2>$null)".Trim() }

# 2. The page and the two health addresses, over HTTPS, trusted through our CA only.
$page = curl.exe @site --max-time 15 -w "`n%{http_code}" "https://$SiteName/"
Add-Result 'The chat page is served over HTTPS with a certificate from our CA' ($LASTEXITCODE -eq 0 -and $page[-1] -eq '200' -and "$page" -match '<html') "curl exit $LASTEXITCODE, status $($page[-1])"
$readyz = curl.exe @site --max-time 15 "https://$SiteName/readyz"
Add-Result 'The service reports it can reach the database' ("$readyz" -match '"ready"') "$readyz"
$http = curl.exe -s -o NUL --max-time 10 -w '%{http_code} %{redirect_url}' --resolve "${SiteName}:80:$EntryIp" "http://$SiteName/"
Add-Result 'Plain HTTP redirects to HTTPS' ("$http" -match "^30[1278] https://$([regex]::Escape($SiteName))") "$http"
$hsts = curl.exe @site --max-time 15 -o NUL -D - "https://$SiteName/" | Select-String -Pattern '^strict-transport-security:' | Select-Object -First 1
Add-Result 'The site tells browsers to keep using HTTPS' ([bool] $hsts) "$hsts"

# 3. A question. Either a sourced answer, or (model not opened to the cluster yet) a prompt, plain refusal.
$watch = [Diagnostics.Stopwatch]::StartNew()
$chat = Send-Json '/api/chat' '{"messages":[{"role":"student","text":"my wifi keeps dropping out"}]}' 90
$seconds = [math]::Round($watch.Elapsed.TotalSeconds, 1)
$answered = $chat.Code -eq '200' -and $chat.Body -match '"reply"'
$refused  = $chat.Code -eq '503' -and $chat.Body -match '"unavailable"' -and $seconds -lt 20
$summary  = if ($answered) { "answered in $seconds s" } elseif ($refused) { "model not reachable from the cluster: 'unavailable' after $seconds s" } else { "status $($chat.Code) after $seconds s" }
Add-Result $(if ($RequireAnswers) { 'A question gets an answer' } else { 'A question gets an answer, or a prompt "not available"' }) ($answered -or ($refused -and -not $RequireAnswers)) $summary

# 4. A ticket is stored and can be read back by the staff command, then closed.
$ticket = Send-Json '/api/tickets' '{"handover":{"category":"wifi","problem_summary":"Automated test ticket from Test-ChatService. Please ignore.","steps_tried":[]},"contact_email":"test@example.ac.uk","include_conversation":false,"messages":[]}' 30
$reference = if ($ticket.Body -match '"reference"\s*:\s*"(IT-[A-Z0-9]{4}-[A-Z0-9]{4})"') { $Matches[1] }
Add-Result 'Sending a ticket returns a reference' ($ticket.Code -eq '201' -and $reference) "status $($ticket.Code), reference $reference"
if ($reference) {
    $ticketTool = Join-Path $PSScriptRoot '..\platform\chat\Invoke-TicketTool.ps1'
    $shown = & $ticketTool show $reference 2>&1
    Add-Result 'The ticket is in the database and the staff tool shows it' ("$shown" -match 'Automated test ticket') "show exit $LASTEXITCODE"
    # The service's own login can add a ticket and must not be able to read it back: its pod runs the
    # same staff command and has to be refused by the database.
    $fromService = kubectl exec -n $ns $pod -- python -m chat.tickets show $reference 2>&1
    # Only the database saying "permission denied" counts. Any other failure would look the same from the exit code.
    Add-Result 'The chat service itself cannot read the ticket back' ($LASTEXITCODE -ne 0 -and "$fromService" -match 'permission denied for table tickets' -and "$fromService" -notmatch 'Automated test ticket') `
        "exit $LASTEXITCODE; $(@($fromService | Where-Object { "$_" -match 'permission|database' } | Select-Object -First 1) -join '')"
    $closed = & $ticketTool close $reference 2>&1
    Add-Result 'The staff tool closes it' ($LASTEXITCODE -eq 0 -and "$closed" -match 'Closed') "$closed"
}

# 5. The container: not root, cannot write to its own files, holds no key to Kubernetes.
$uid = kubectl exec -n $ns $pod -- id -u
Add-Result 'The service does not run as root' ("$uid" -eq '10001') "user id $uid"
$write = Invoke-InCopy @'
try:
    open('/tmp/x', 'w'); print('WROTE')
except OSError as problem:
    print(problem.strerror)
'@
Add-Result 'The container cannot write to its own filesystem' ($write -eq 'Read-only file system') "write attempt said: $write"
$token = Invoke-InCopy "import os; print(os.path.exists('/var/run/secrets/kubernetes.io/serviceaccount/token'))"
Add-Result 'The pod holds no Kubernetes credentials' ($token -eq 'False') "token file present: $token"

# 6. What the service may connect to. The database must be reachable (otherwise "blocked" below would
#    prove nothing); the Kubernetes API, the storage machine and the internet must not be.
$reach = Invoke-InCopy @'
import socket
for name, host, port in [('database', 'chatbot-db-rw', 5432), ('kubernetes', '10.43.0.1', 443), ('storage', '10.50.0.30', 22), ('internet', '1.1.1.1', 443)]:
    try:
        socket.create_connection((host, port), timeout=4).close(); print(name + '=open', end=' ')
    except OSError:
        print(name + '=blocked', end=' ')
'@
Add-Result 'The service can reach the database and nothing else it was tried against' ($reach -eq 'database=open kubernetes=blocked storage=blocked internet=blocked') $reach

# The database connection checks who it is talking to: it works with the database's own certificate
# authority, and is refused when told to trust the public ones instead. The login is never printed.
$tls = Invoke-InCopy @'
import os, psycopg
def attempt(**extra):
    try:
        psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5, **extra).close(); return 'connected'
    except psycopg.OperationalError as problem:
        return 'certificate refused' if 'certificate verify failed' in str(problem) else 'failed otherwise'
print(os.environ.get('PGSSLMODE'), '|', attempt(), '|', attempt(sslrootcert='/etc/ssl/certs/ca-certificates.crt'))
'@
Add-Result 'The database connection is encrypted and checks the server''s certificate' ($tls -eq 'verify-full | connected | certificate refused') $tls

# 7. Who may connect to the service: only the entry point. A pod beside it in the same namespace may not.
$podIp = $ready[0].status.podIP
$probeName = "chat-check-probe-$(Get-Date -Format HHmmss)"
$probePod = @{
    apiVersion = 'v1'; kind = 'Pod'; metadata = @{ name = $probeName; namespace = $ns }
    # The namespace refuses pods that do not give up root and extra privileges, so the probe does too.
    spec = @{ restartPolicy = 'Never'; enableServiceLinks = $false
        securityContext = @{ runAsNonRoot = $true; runAsUser = 10001; seccompProfile = @{ type = 'RuntimeDefault' } }
        containers = @(@{
        name = 'probe'; image = $ready[0].spec.containers[0].image; imagePullPolicy = 'Never'
        securityContext = @{ allowPrivilegeEscalation = $false; capabilities = @{ drop = @('ALL') } }
        command = @('python', '-c', "import socket`ntry:`n    socket.create_connection(('$podIp', 8000), timeout=4); print('OPEN')`nexcept OSError:`n    print('BLOCKED')") }) }
} | ConvertTo-Json -Depth 8
$probePod | kubectl apply -f - 2>$null | Out-Null
kubectl wait -n $ns --for=jsonpath='{.status.phase}'=Succeeded "pod/$probeName" --timeout=60s 2>$null | Out-Null
$probe = kubectl logs -n $ns $probeName 2>$null
kubectl delete pod $probeName -n $ns --ignore-not-found --wait=false 2>$null | Out-Null
Add-Result 'Another pod in the namespace cannot connect to the service directly' ("$probe" -eq 'BLOCKED') "probe said: $probe"

# 8. The entry point turns requests away when they come too fast.
# Each of the entry point's three copies counts separately, so it takes more than one request at a time
# to reach the limit: 600 requests, 80 at once. (150 sent one after another were all served.)
$codes = curl.exe @site -Z --parallel-max 80 --max-time 30 -o NUL -w '%{http_code}\n' "https://$SiteName/healthz?n=[1-600]"
$limited = @($codes | Where-Object { $_ -eq '429' }).Count
Add-Result 'A flood of requests is partly turned away at the entry point (429)' ($limited -gt 0 -and $codes -contains '200') "600 requests, 80 at a time: $limited refused, $(@($codes | Where-Object { $_ -eq '200' }).Count) served"
Start-Sleep -Seconds 5      # let the limit's allowance refill before anything else uses the site

# 9. The daily clean-up of old tickets runs to the end when started by hand.
$job = "purge-check-$(Get-Date -Format HHmmss)"
kubectl create job $job -n $ns --from=cronjob/purge-old-tickets 2>$null | Out-Null
kubectl wait -n $ns --for=condition=complete "job/$job" --timeout=120s 2>$null | Out-Null
$done = $LASTEXITCODE -eq 0
$said = kubectl logs -n $ns "job/$job" 2>$null
kubectl delete job $job -n $ns --ignore-not-found --wait=false 2>$null | Out-Null
Add-Result 'The job that deletes tickets over 90 days old completes' $done "$said"

Complete-Test 'chat-service-check'
