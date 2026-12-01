<#
Tells Proxmox to keep the three Kubernetes node machines running: if a Proxmox node fails, its machine is
restarted on another node, and goes home again when its own node returns.

Run with your normal account, after 04-create-guests.ps1. Safe to run again.
The part that runs on a node is cluster\enable-ha.sh.
#>

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

$target = "root@$($ProxmoxNodes[0].Ip)"
$homes  = $ProxmoxNodes | ForEach-Object { "$($_.Guest.Id)=$($_.Name)" }

scp @SshOptions (Join-Path $PSScriptRoot 'cluster\enable-ha.sh') "${target}:/root/enable-ha.sh"
Assert-Ok 'Copying the high-availability script'
ssh @SshOptions $target "sed -i 's/\r$//' /root/enable-ha.sh && bash /root/enable-ha.sh $($homes -join ' ') && rm -f /root/enable-ha.sh"
Assert-Ok 'Enabling high availability'
