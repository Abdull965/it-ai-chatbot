<#
Sends bad requests to the chat service through the entry point and checks each gets the documented
status and the standard error shape {"code": ..., "message": ...} (services/chat/README.md, "Calling it").
Also checks the response headers: no server version, and the basic security headers present.

Sends 12 requests. Creates no ticket (every ticket request here is meant to be refused). If a ticket is
created anyway, the check fails and prints the reference so it can be closed.
#>

param(
    [string] $CaCert   = "$HOME\.eam\eam-ca.crt",
    [string] $EntryIp  = '10.50.0.200',
    [string] $SiteName = 'chat.eam.test',
    [int] $MaxBodyBytes = 0     # the service's limit; read from a pod if 0
)

. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$env:KUBECONFIG = "$HOME\.kube\eam-cluster.yaml"
$site = @('--ssl-no-revoke', '--cacert', $CaCert, '--resolve', "${SiteName}:443:$EntryIp", '-s', '--max-time', '30')
if ($MaxBodyBytes -eq 0) { $MaxBodyBytes = [int](kubectl exec -n chatbot deploy/chat -- python -c "from chat.web.app import MAX_BODY_BYTES; print(MAX_BODY_BYTES)") }

# Sends a request and returns status, headers and body. The body is sent from a file, byte for byte.
function Send-Request([string] $Method, [string] $Path, [string] $Body = $null, [string] $ContentType = 'application/json') {
    $headersFile = Join-Path $env:TEMP "edge-h-$PID.txt"
    $curlArgs = @($site + @('-X', $Method, '-D', $headersFile, '-w', "`n%{http_code}"))
    $bodyFile = Join-Path $env:TEMP "edge-b-$PID.bin"
    if ($Method -eq 'POST') {
        [IO.File]::WriteAllText($bodyFile, "$Body")
        $curlArgs += @('-H', "Content-Type: $ContentType", '--data-binary', "@$bodyFile")
    }
    try {
        $out = curl.exe @curlArgs "https://$SiteName$Path"
        $lines = @("$($out -join "`n")" -split "`n")
        [pscustomobject]@{ Code = $lines[-1]; Body = ($lines[0..([math]::Max(0, $lines.Count - 2))] -join "`n"); Headers = (Get-Content $headersFile -Raw) }
    } finally { Remove-Item $headersFile, $bodyFile -ErrorAction SilentlyContinue }
}

# True when the body is exactly {"code": <expected>, "message": <non-empty text>}.
function Test-ErrorShape($Response, [string] $Code) {
    try { $json = $Response.Body | ConvertFrom-Json } catch { return $false }
    $names = @($json.PSObject.Properties.Name | Sort-Object)
    ($names -join ',') -eq 'code,message' -and $json.code -eq $Code -and "$($json.message)".Length -gt 0
}

function Add-EdgeResult([string] $Name, $Response, [string[]] $Statuses, [string] $Code) {
    $ok = ($Response.Code -in $Statuses) -and (Test-ErrorShape $Response $Code)
    $ticket = if ($Response.Body -match '(IT-[A-Z0-9]{4}-[A-Z0-9]{4})') { " TICKET CREATED $($Matches[1])" } else { '' }
    Add-Result $Name $ok "status $($Response.Code), body $($Response.Body.Substring(0, [math]::Min(140, $Response.Body.Length)))$ticket"
}

$goodHandover = '"handover":{"category":"wifi","problem_summary":"Tester edge case. Please ignore.","steps_tried":[]}'

Add-EdgeResult 'Malformed JSON on /api/chat is refused as invalid_request' (Send-Request POST '/api/chat' '{"messages": [') @('400', '422') 'invalid_request'
Add-EdgeResult 'An empty messages list is refused as invalid_request' (Send-Request POST '/api/chat' '{"messages": []}') @('400', '422') 'invalid_request'
Add-EdgeResult 'An empty body is refused as invalid_request' (Send-Request POST '/api/chat' '') @('400', '422') 'invalid_request'
Add-EdgeResult 'A body that is a JSON list, not an object, is refused' (Send-Request POST '/api/chat' '[1,2,3]') @('400', '422') 'invalid_request'
$big = '{"messages":[{"role":"student","text":"' + ('a' * ($MaxBodyBytes + 1000)) + '"}]}'
Add-EdgeResult "A body over the limit ($MaxBodyBytes bytes) is refused as too_large" (Send-Request POST '/api/chat' $big) @('413') 'too_large'
$long = '{"messages":[{"role":"student","text":"' + ('a' * 2001) + '"}]}'
Add-EdgeResult 'A student message of 2,001 characters is refused as invalid_request' (Send-Request POST '/api/chat' $long) @('400', '422') 'invalid_request'
$wrong = Send-Request GET '/api/chat'
Add-EdgeResult 'GET on /api/chat is refused with 405' $wrong @('405') 'invalid_request'
Add-Result 'The 405 answer says which method is allowed' ($wrong.Headers -match '(?im)^allow:\s*POST') "$(([regex]::Match($wrong.Headers, '(?im)^allow:.*$')).Value.Trim())"
Add-EdgeResult 'An unknown address gets 404 not_found' (Send-Request GET '/no-such-page') @('404') 'not_found'
Add-EdgeResult 'A ticket with an invalid email is refused' (Send-Request POST '/api/tickets' "{$goodHandover,`"contact_email`":`"not-an-email`",`"include_conversation`":false,`"messages`":[]}") @('400', '422') 'invalid_request'
$leak = '{"handover":{"category":"wifi","problem_summary":"Please email me at someone.else@example.com about this","steps_tried":[]},"contact_email":"test@example.ac.uk","include_conversation":false,"messages":[]}'
Add-EdgeResult 'A ticket whose summary contains an email address is refused' (Send-Request POST '/api/tickets' $leak) @('400', '422') 'invalid_request'
$wrongType = Send-Request POST '/api/chat' 'messages=hello' 'application/x-www-form-urlencoded'
Add-EdgeResult 'A form-encoded body is refused as invalid_request' $wrongType @('400', '415', '422') 'invalid_request'

# Headers on a normal page and on an error.
$page = Send-Request GET '/'
$h = $page.Headers
Add-Result 'No Server header naming software or version' (-not ($h -match '(?im)^server:') -and -not ($wrong.Headers -match '(?im)^server:')) "$(([regex]::Match($h, '(?im)^server:.*$')).Value.Trim())"
Add-Result 'No X-Powered-By header' (-not ($h -match '(?im)^x-powered-by:')) ''
foreach ($name in 'Content-Security-Policy', 'X-Content-Type-Options', 'Referrer-Policy', 'Strict-Transport-Security') {
    $line = ([regex]::Match($h, "(?im)^${name}:.*$")).Value.Trim()
    Add-Result "The page carries $name" ([bool]$line) $line
}

Complete-Test 'chat-api-edges'
