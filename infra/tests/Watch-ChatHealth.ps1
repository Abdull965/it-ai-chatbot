<#
Asks https://chat.eam.test/healthz and /readyz once a second and writes one CSV line per request, until
the stop file appears or MaxMinutes pass. Used to measure what visitors see while copies of the service
or the database are replaced. Run it hidden in the background; read the CSV with Measure-ChatGaps.ps1.
#>

param(
    [Parameter(Mandatory)] [string] $CsvPath,
    [Parameter(Mandatory)] [string] $StopFile,
    [string] $CaCert   = "$HOME\.eam\eam-ca.crt",
    [string] $EntryIp  = '10.50.0.200',
    [string] $SiteName = 'chat.eam.test',
    [int] $MaxMinutes  = 30
)

'time,path,code,seconds' | Set-Content -Encoding ascii $CsvPath
$deadline = (Get-Date).AddMinutes($MaxMinutes)
while (-not (Test-Path $StopFile) -and (Get-Date) -lt $deadline) {
    $tick = Get-Date
    foreach ($path in '/healthz', '/readyz') {
        $stamp = (Get-Date).ToString('yyyy-MM-ddTHH:mm:ss.fff')
        $result = curl.exe -s -o NUL --ssl-no-revoke --cacert $CaCert --resolve "${SiteName}:443:$EntryIp" --max-time 3 -w '%{http_code},%{time_total}' "https://$SiteName$path"
        "$stamp,$path,$result" | Add-Content -Encoding ascii $CsvPath
    }
    $rest = 1000 - ((Get-Date) - $tick).TotalMilliseconds
    if ($rest -gt 0) { Start-Sleep -Milliseconds $rest }
}
