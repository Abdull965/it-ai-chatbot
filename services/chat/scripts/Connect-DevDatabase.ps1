<#
Opens a private tunnel from this PC to the chatbot's database, for development and for loading help pages.

    . .\scripts\Connect-DevDatabase.ps1      (note the leading dot: it sets DATABASE_URL in your session)

The database only accepts connections from inside the cluster. This uses your cluster administrator
access (kubectl) to forward one local port to the database's primary copy. The connection is still
encrypted. It uses the database owner's login (the secret chatbot-db-app), which may do everything in
the chatbot database, not the chat service's own narrower login. The password is read from the cluster
straight into an environment variable for this session; it is never printed or written to a file.

Stop the tunnel with:  Stop-Job $devDatabaseTunnel; Remove-Job $devDatabaseTunnel
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [int]    $LocalPort  = 15432
)

$env:KUBECONFIG = $Kubeconfig

# Always tunnel to whichever copy is the primary right now; it changes after a takeover.
$primary = kubectl get cluster chatbot-db -n chatbot -o jsonpath='{.status.currentPrimary}'
if (-not $primary) { throw 'Could not find the database''s primary copy. Is the cluster reachable?' }

$global:devDatabaseTunnel = Start-Job -ScriptBlock {
    param($config, $pod, $port)
    $env:KUBECONFIG = $config
    # kubectl's tunnel gives up entirely if one connection through it ends abruptly ("lost connection
    # to pod"). Start it again each time, so one bad connection does not end the session.
    while ($true) {
        kubectl port-forward -n chatbot "pod/$pod" "${port}:5432"
        Start-Sleep -Milliseconds 300
    }
} -ArgumentList $Kubeconfig, $primary, $LocalPort

# Wait until the tunnel answers.
$deadline = (Get-Date).AddSeconds(20)
while (-not (Test-NetConnection 127.0.0.1 -Port $LocalPort -InformationLevel Quiet -WarningAction SilentlyContinue)) {
    if ((Get-Date) -gt $deadline) { throw 'The tunnel did not open within 20 seconds.' }
    Start-Sleep -Milliseconds 500
}

$login = (kubectl get secret chatbot-db-app -n chatbot -o json | ConvertFrom-Json).data
$decode = { param($value) [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($value)) }
$user = & $decode $login.username
$password = [uri]::EscapeDataString((& $decode $login.password))

# sslmode=require: encrypted, but the server's name is not checked, because through the tunnel the
# server appears as 127.0.0.1 and its certificate is for its name inside the cluster.
# gssencmode=disable: skip an extra opening handshake (for a kind of login we do not use). The server
# answers it by dropping the connection, which is what was making the tunnel give up.
$env:DATABASE_URL = "postgresql://${user}:${password}@127.0.0.1:${LocalPort}/chatbot?sslmode=require&gssencmode=disable"
Write-Host "Tunnel open to $primary on port $LocalPort. DATABASE_URL is set for this session."
