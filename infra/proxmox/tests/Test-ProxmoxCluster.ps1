<#
Checks that the Proxmox layer is in the state the build scripts promise, from this PC, without changing anything:

  - every Proxmox node answers, sees all three nodes and has quorum;
  - every node has the shared disk active and its own iSCSI session to the storage machine;
  - the high-availability manager has an active master and an active local manager on every node, and each
    Kubernetes node's machine is started on its home node;
  - each home rule prefers the machine's own node, and restarts are placed by memory and processor (static CRS);
  - every disk of every Kubernetes node's machine is on the shared storage, so it can run on any node;
  - this PC cannot reach the storage machine's iSCSI port, while it can reach its SSH port (the control, which
    shows the probe can tell "blocked" from "machine down");
  - the old Hyper-V machines that used the same addresses are switched off.

    .\Test-ProxmoxCluster.ps1

Run it after Start-Cluster.ps1, after a failover exercise, or after any change to the Proxmox layer.
#>

param(
    [string] $Plan = (Join-Path $PSScriptRoot '..\nodes.ps1')
)

. (Join-Path $PSScriptRoot '..\..\tests\lib\Results.ps1')
. $Plan

# Runs a command on a Proxmox node and returns its output lines, or nothing if the node does not answer.
# Remote commands here use no double quotes: Windows PowerShell 5.1 strips them from native arguments.
function Invoke-OnNode([string] $Ip, [string] $Command) {
    & { $ErrorActionPreference = 'Continue'; ssh @SshOptions "root@$Ip" $Command 2>$null }
}

function Test-TcpPort([string] $Ip, [int] $Port) {
    $client = New-Object Net.Sockets.TcpClient
    try { $client.ConnectAsync($Ip, $Port).Wait(3000) -and $client.Connected } catch { $false } finally { $client.Dispose() }
}

$count = $ProxmoxNodes.Count
$iscsiTarget = "iqn.2026-11.test.eam:$($StorageVm.Name)"

# 1. Membership and quorum, as each node sees it.
foreach ($node in $ProxmoxNodes) {
    $status = Invoke-OnNode $node.Ip 'pvecm status'
    $quorate = "$status" -match 'Quorate:\s+Yes'
    $members = if ("$status" -match 'Nodes:\s+(\d+)') { [int] $Matches[1] } else { 0 }
    Add-Result "$($node.Name) is in a quorate cluster of $count" ($quorate -and $members -eq $count) `
        $(if ($status) { "nodes: $members, quorate: $quorate" } else { 'no answer over SSH' })
}

# 2. Shared storage and the iSCSI session under it, on every node.
foreach ($node in $ProxmoxNodes) {
    $storage = Invoke-OnNode $node.Ip 'pvesm status --storage shared | tail -1; pvesm status --storage san | tail -1'
    $sessions = Invoke-OnNode $node.Ip 'iscsiadm -m session'
    $sharedOk = @($storage | Where-Object { $_ -match '^shared\s+lvm\s+active\s' }).Count -eq 1
    $sanOk = @($storage | Where-Object { $_ -match '^san\s+iscsi\s+active\s' }).Count -eq 1
    $sessionOk = "$sessions" -match ([regex]::Escape("$($StorageVm.Ip):3260") + '.*' + [regex]::Escape($iscsiTarget))
    Add-Result "$($node.Name) has the shared storage active over iSCSI" ($sharedOk -and $sanOk -and $sessionOk) `
        "shared active: $sharedOk, san active: $sanOk, session to ${iscsiTarget}: $sessionOk"
}

# 3. High availability. Asked of the first node that answers, since the status is cluster-wide.
$ha = $null
foreach ($node in $ProxmoxNodes) { $ha = Invoke-OnNode $node.Ip 'ha-manager status'; if ($ha) { break } }
$master = @($ha | Where-Object { $_ -match '^master ' }) -join ''
Add-Result 'HA manager has an active master' ($master -match '^master \S+ \(active,') $master
foreach ($node in $ProxmoxNodes) {
    $lrm = @($ha | Where-Object { $_ -match "^lrm $([regex]::Escape($node.Name)) " }) -join ''
    Add-Result "HA local manager active on $($node.Name)" ($lrm -match '\(active,') $lrm
}
foreach ($node in $ProxmoxNodes) {
    $id = $node.Guest.Id
    $service = @($ha | Where-Object { $_ -match "^service vm:$id " }) -join ''
    Add-Result "$($node.Guest.Name) (vm:$id) is started on its home node $($node.Name)" `
        ($service -eq "service vm:$id ($($node.Name), started)") $(if ($service) { $service } else { 'not under HA' })
}

# 4. Placement rules and how restarts are placed.
$config = Invoke-OnNode $ProxmoxNodes[0].Ip 'cat /etc/pve/ha/rules.cfg; echo; grep ^crs: /etc/pve/datacenter.cfg'
$rules = @{}
$current = $null
foreach ($line in $config) {
    if ($line -match '^node-affinity: (\S+)') { $current = $Matches[1]; $rules[$current] = @{ Text = '' } }
    elseif ($line -match '^\S') { $current = $null }
    elseif ($current) { $rules[$current].Text += "$($line.Trim());" }
}
foreach ($node in $ProxmoxNodes) {
    $id = $node.Guest.Id
    $rule = $rules["home-$id"]
    $ok = $false
    $detail = 'rule missing'
    if ($rule -and $rule.Text -match "resources vm:$id;" -and $rule.Text -match 'nodes ([^;]+);') {
        $priority = @{}
        foreach ($entry in $Matches[1] -split ',') { $n, $p = $entry -split ':'; $priority[$n] = [int] $(if ($p) { $p } else { 0 }) }
        $others = @($priority.Keys | Where-Object { $_ -ne $node.Name })
        # Preferred, not pinned: the machine must be allowed on every other node, below its home.
        $ok = $priority.ContainsKey($node.Name) -and $others.Count -eq ($count - 1) -and
              @($others | Where-Object { $priority[$_] -ge $priority[$node.Name] }).Count -eq 0 -and $rule.Text -notmatch 'strict 1'
        $detail = $rule.Text
    }
    Add-Result "home-$id prefers $($node.Name) and allows every other node" $ok $detail
}
$crs = @($config | Where-Object { $_ -match '^crs:' }) -join ''
Add-Result 'Restarts are placed by memory and processor (static CRS)' ($crs -match 'ha=static') $crs

# 5. Every disk of every guest is on the shared storage. The configuration files are visible from any node.
foreach ($node in $ProxmoxNodes) {
    $id = $node.Guest.Id
    $lines = Invoke-OnNode $ProxmoxNodes[0].Ip "grep -H -E '^(scsi|ide|sata|virtio|efidisk|tpmstate|unused)[0-9]+:' /etc/pve/nodes/*/qemu-server/$id.conf"
    $disks = @($lines | ForEach-Object {
        if ($_ -match '/nodes/([^/]+)/qemu-server/\d+\.conf:(\w+): ([^:,]+)') { [pscustomobject]@{ Node = $Matches[1]; Slot = $Matches[2]; Storage = $Matches[3] } } })
    $local = @($disks | Where-Object { $_.Storage -notin 'shared', 'none' })
    $owners = @($disks.Node | Sort-Object -Unique)
    Add-Result "$($node.Guest.Name) keeps every disk on the shared storage" ($disks.Count -gt 0 -and $local.Count -eq 0 -and $owners.Count -eq 1) `
        "on $($owners -join ', '): $(($disks | ForEach-Object { "$($_.Slot)=$($_.Storage)" }) -join ', ')"
}

# 6. The storage machine's iSCSI port is closed to this PC; SSH is the control.
$iscsiOpen = Test-TcpPort $StorageVm.Ip 3260
$sshOpen = Test-TcpPort $StorageVm.Ip 22
Add-Result "This PC cannot reach iSCSI on $($StorageVm.Name), but can reach its SSH" ((-not $iscsiOpen) -and $sshOpen) `
    "port 3260 reachable: $iscsiOpen; port 22 reachable: $sshOpen"

# 7. A Hyper-V machine with a guest's name would be a leftover of the old design (deleted 2026-11-25) or the
#    work of a script written for it, and would share the guest's address. None may be running.
foreach ($node in $ProxmoxNodes) {
    $old = Get-VM -Name $node.Guest.Name -ErrorAction SilentlyContinue
    Add-Result "Old Hyper-V machine $($node.Guest.Name) is not running" ((-not $old) -or $old.State -eq 'Off') `
        $(if ($old) { "state: $($old.State)" } else { 'does not exist' })
}

Complete-Test 'proxmox-cluster-check'
