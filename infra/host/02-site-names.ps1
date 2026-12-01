#Requires -RunAsAdministrator
<#
Lets the browser on this PC find the cluster's sites by name.

The names (grafana.eam.test and so on) are private: no public name service knows them. Windows keeps a
small file of names it should resolve by itself, and this adds ours to it, all pointing at the cluster's
entry point. Run once, as administrator. Safe to run again. To undo, run it with -Remove.

The browser will still warn about the certificate until you choose to trust the project's private
certificate authority (%USERPROFILE%\.eam\eam-ca.crt). That is a separate decision and is not done here.
#>

param(
    [string]   $EntryIp = '10.50.0.200',
    [string[]] $Names   = @('grafana.eam.test', 'chat.eam.test'),
    [switch]   $Remove
)

$ErrorActionPreference = 'Stop'
$hostsFile = Join-Path $env:windir 'System32\drivers\etc\hosts'
$marker    = '# EAM project'          # every line we add carries this, so we only ever touch our own

$kept = @(Get-Content $hostsFile | Where-Object { $_ -notmatch [regex]::Escape($marker) })
$ours = if ($Remove) { @() } else { $Names | ForEach-Object { "$EntryIp  $_  $marker" } }

Copy-Item $hostsFile "$hostsFile.eam-backup" -Force
Set-Content -Path $hostsFile -Value ($kept + $ours) -Encoding ascii

if ($Remove) { Write-Host 'Removed the project''s names from the hosts file.' }
else { Write-Host "Added: $($Names -join ', ') -> $EntryIp. A copy of the old file is at $hostsFile.eam-backup" }
