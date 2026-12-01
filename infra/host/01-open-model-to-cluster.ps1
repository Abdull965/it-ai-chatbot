#Requires -RunAsAdministrator
<#
Lets the cluster reach the AI model server (Ollama) running on this PC, and nothing else reach it.

Ollama normally answers only this PC itself. The chatbot runs inside the cluster, on the three virtual
machines, so it needs a way in. This script:
  1. Makes Ollama listen on the PC's address on the private cluster network (10.50.0.1), not on your
     home network or Wi-Fi.
  2. Adds one Windows Firewall rule that lets only the three cluster machines connect to it.
  3. Sets how many requests Ollama answers at once, and keeps the model loaded between requests.
  4. Restarts Ollama so the settings take effect.

Ollama has no password of its own, which is why it is tied to that one network and those three addresses.
Run once, as administrator. Safe to run again. To undo, run it with -Remove.
#>

param(
    [int]    $ParallelRequests = 4,
    [switch] $Remove
)

$ErrorActionPreference = 'Stop'
$ruleName    = 'EAM cluster to Ollama'
$listenOn    = '10.50.0.1:11434'
$clusterIps  = '10.50.0.11', '10.50.0.12', '10.50.0.13'
$settings    = @{
    OLLAMA_HOST         = $listenOn
    OLLAMA_NUM_PARALLEL = "$ParallelRequests"
    # How long the model stays loaded after its last answer. Longer makes the next first answer quick,
    # but while loaded the model holds about 20 GB of graphics memory, 8 GB of the PC's memory and about
    # 30 GB of its commit allowance (measured 2026-11-25). With the cluster and another program running, 30
    # minutes left the PC 2 GB from its commit limit, so this is five. Raise it for a demonstration.
    OLLAMA_KEEP_ALIVE   = '5m'
}

function Restart-Ollama {
    Get-Process 'ollama', 'ollama app' -ErrorAction SilentlyContinue | Stop-Process -Force
    $app = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
    if (-not (Test-Path $app)) { throw "Ollama was not found at $app. Start it by hand from the Start menu." }
    Start-Process $app
}

if ($Remove) {
    foreach ($name in $settings.Keys) {
        [Environment]::SetEnvironmentVariable($name, $null, 'User')
        # This window may still hold the setting, and the Ollama started below would inherit it.
        Remove-Item "env:$name" -ErrorAction SilentlyContinue
    }
    Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Restart-Ollama
    Write-Host 'Removed. Ollama answers only this PC again.'
    return
}

if (-not (Get-NetIPAddress -IPAddress '10.50.0.1' -ErrorAction SilentlyContinue)) {
    throw 'This PC has no address 10.50.0.1. Run infra\hyperv\01-network.ps1 first.'
}

# These are settings for your own account, which is the account Ollama runs under. They are also set
# for this window, because the Ollama started below inherits this window's settings, not the saved
# ones. (On 2026-11-25 the first run left Ollama listening where it was, for want of that.)
foreach ($name in $settings.Keys) {
    [Environment]::SetEnvironmentVariable($name, $settings[$name], 'User')
    Set-Item "env:$name" $settings[$name]
}

if (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue) {
    Write-Host "Firewall rule already exists: $ruleName"
} else {
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort 11434 `
        -LocalAddress '10.50.0.1' -RemoteAddress $clusterIps -Profile Any | Out-Null
    Write-Host "Added firewall rule: $ruleName (only $($clusterIps -join ', ') may connect)"
}

Restart-Ollama

# Confirm it is listening where it should, and no longer anywhere else.
$deadline = (Get-Date).AddSeconds(30)
do {
    Start-Sleep -Seconds 2
    $listening = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue
} while (-not $listening -and (Get-Date) -lt $deadline)
if (-not $listening) { throw 'Ollama did not start listening within 30 seconds.' }
$listening | Format-Table LocalAddress, LocalPort -AutoSize
if (@($listening.LocalAddress | Where-Object { $_ -ne '10.50.0.1' })) { throw "Ollama is listening on $($listening.LocalAddress -join ', '), not only on 10.50.0.1. Close it from its tray icon and run this again." }
Write-Host "Ollama is listening on $listenOn. From now on, tell this project's tools on this PC where it is with:  `$env:OLLAMA_URL = 'http://$listenOn'"
