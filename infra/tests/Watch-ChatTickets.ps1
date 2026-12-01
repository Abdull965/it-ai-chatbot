<#
Sends one test ticket to https://chat.eam.test/api/tickets about once a second and writes one CSV line
per request (time, status, reference, seconds), until the stop file appears or MaxMinutes pass.
Used to measure how long tickets fail while the database changes primary. Every ticket it creates is
marked as a test; close them afterwards with the references in the CSV.
#>

param(
    [Parameter(Mandatory)] [string] $CsvPath,
    [Parameter(Mandatory)] [string] $StopFile,
    [string] $CaCert   = "$HOME\.eam\eam-ca.crt",
    [string] $EntryIp  = '10.50.0.200',
    [string] $SiteName = 'chat.eam.test',
    [int] $MaxMinutes  = 10
)

$body = Join-Path $env:TEMP "tester-ticket-$PID.json"
[IO.File]::WriteAllText($body, '{"handover":{"category":"wifi","problem_summary":"Automated failover test ticket from Watch-ChatTickets. Please ignore.","steps_tried":[]},"contact_email":"test@example.ac.uk","include_conversation":false,"messages":[]}')
'time,code,reference,seconds' | Set-Content -Encoding ascii $CsvPath
$deadline = (Get-Date).AddMinutes($MaxMinutes)
try {
    while (-not (Test-Path $StopFile) -and (Get-Date) -lt $deadline) {
        $tick = Get-Date
        $stamp = $tick.ToString('yyyy-MM-ddTHH:mm:ss.fff')
        $out = curl.exe -s --ssl-no-revoke --cacert $CaCert --resolve "${SiteName}:443:$EntryIp" --max-time 15 -H 'Content-Type: application/json' --data-binary "@$body" -w "`n%{http_code},%{time_total}" "https://$SiteName/api/tickets"
        $lines = @("$($out -join "`n")" -split "`n")
        $code, $seconds = $lines[-1] -split ','
        $reference = if ("$lines" -match '(IT-[A-Z0-9]{4}-[A-Z0-9]{4})') { $Matches[1] } else { '' }
        "$stamp,$code,$reference,$seconds" | Add-Content -Encoding ascii $CsvPath
        $rest = 1000 - ((Get-Date) - $tick).TotalMilliseconds
        if ($rest -gt 0) { Start-Sleep -Milliseconds $rest }
    }
} finally { Remove-Item $body -ErrorAction SilentlyContinue }
