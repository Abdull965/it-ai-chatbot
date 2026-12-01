<#
Asks two sites for a page once a second and writes down whether each answered and how fast.

  - probe.eam.test    a stateless site with a copy on every node
  - grafana.eam.test  a single-copy service with its data on replicated storage

Run it in its own window while a node is taken away. It stops when the stop file appears.
Every line goes to a CSV file, which Measure-Outage.ps1 turns into "longest gap" figures.
#>

param(
    [Parameter(Mandatory)] [string] $LogPath,
    [Parameter(Mandatory)] [string] $StopFile,
    [string] $EntryIp    = '10.50.0.200',
    [string] $CaCert     = "$HOME\.eam\eam-ca.crt",
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$env:KUBECONFIG = $Kubeconfig
$targets = [ordered]@{ site = 'https://probe.eam.test/'; grafana = 'https://grafana.eam.test/api/health' }
'time,target,ok,millis' | Out-File $LogPath -Encoding ascii

# One request with a two-second limit. Returns whether it got HTTP 200 and how long it took.
function Test-Target([string] $Url) {
    $name = ([uri] $Url).Host
    $out = curl.exe -s -o NUL --max-time 2 --ssl-no-revoke --cacert $CaCert --resolve "${name}:443:$EntryIp" -w '%{http_code} %{time_total}' $Url
    $code, $seconds = "$out" -split ' '
    [pscustomobject]@{ Ok = ($code -eq '200'); Millis = [int] ([double] $seconds * 1000) }
}

$nodes = ''
$tick = 0
while (-not (Test-Path $StopFile)) {
    $started = Get-Date
    $stamp = $started.ToString('HH:mm:ss')
    $parts = foreach ($name in $targets.Keys) {
        $r = Test-Target $targets[$name]
        "$stamp,$name,$($r.Ok),$($r.Millis)" | Out-File $LogPath -Append -Encoding ascii
        '{0} {1}' -f $name, $(if ($r.Ok) { "OK {0,4} ms" -f $r.Millis } else { 'DOWN      ' })
    }
    # Node states change slowly, so ask only every fifth second.
    if ($tick % 5 -eq 0) {
        $nodes = (kubectl get nodes --no-headers --request-timeout=2s 2>$null | ForEach-Object { ($_ -split '\s+')[0, 1] -join '=' }) -join '  '
    }
    $colour = if ($parts -match 'DOWN') { 'Red' } else { 'Green' }
    Write-Host ("{0}   {1}   |   {2}" -f $stamp, ($parts -join '   |   '), $nodes) -ForegroundColor $colour
    $tick++
    $rest = 1000 - ((Get-Date) - $started).TotalMilliseconds
    if ($rest -gt 0) { Start-Sleep -Milliseconds $rest }
}
