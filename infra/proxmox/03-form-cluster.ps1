<#
Joins the three Proxmox nodes into one cluster, connects it to the shared disk, and then narrows who
may reach each node's management access.

Run with your normal account, after the three nodes and the storage machine exist. Safe to run again.
The parts that run on the nodes themselves are cluster\join-cluster.sh, cluster\add-shared-storage.sh
and cluster\harden-node.sh.
#>

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot 'nodes.ps1')

function Invoke-OnNode($Node, [string] $Script, [string] $Arguments) {
    $target = "root@$($Node.Ip)"
    scp @SshOptions (Join-Path $PSScriptRoot "cluster\$Script") "${target}:/root/$Script"
    Assert-Ok "Copying $Script to $($Node.Name)"
    ssh @SshOptions $target "sed -i 's/\r$//' /root/$Script && bash /root/$Script $Arguments && rm -f /root/$Script"
    Assert-Ok "$Script on $($Node.Name)"
}

$first = $ProxmoxNodes[0]

foreach ($node in $ProxmoxNodes) {
    Write-Host "`n=== $($node.Name) ==="
    $iscsiName = "iqn.2026-11.test.eam:$($node.Name)"
    if ($node.Name -eq $first.Name) {
        Invoke-OnNode $node 'join-cluster.sh' "$ClusterName $iscsiName"
        continue
    }
    # A node joins by logging in to the first node as root. Let it: hand the first node this node's own
    # public key, and let this node learn the first node's identity. Once joined, Proxmox shares keys itself.
    $nodeKey = ssh @SshOptions "root@$($node.Ip)" 'cat /root/.ssh/id_rsa.pub'
    Assert-Ok "Reading the root public key of $($node.Name)"
    ssh @SshOptions "root@$($first.Ip)" "grep -qxF '$nodeKey' /root/.ssh/authorized_keys || echo '$nodeKey' >> /root/.ssh/authorized_keys"
    Assert-Ok "Letting $($node.Name) log in to $($first.Name)"
    ssh @SshOptions "root@$($node.Ip)" "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new root@$($first.Ip) true"
    Assert-Ok "Checking that $($node.Name) can reach $($first.Name)"
    Invoke-OnNode $node 'join-cluster.sh' "$ClusterName $iscsiName $($first.Ip)"
}

Write-Host "`n=== Shared disk ==="
Invoke-OnNode $first 'add-shared-storage.sh' "$($StorageVm.Ip) iqn.2026-11.test.eam:$($StorageVm.Name)"

# Every node must see the shared storage, or a machine could not be restarted there.
foreach ($node in $ProxmoxNodes) {
    # A node attaches the disk by itself within a few seconds of the storage being announced.
    $deadline = (Get-Date).AddMinutes(2)
    do {
        $state = ssh @SshOptions "root@$($node.Ip)" "pvesm status --storage shared 2>/dev/null | tail -1"
        Assert-Ok "Reading storage state on $($node.Name)"
        if ("$state" -match '\sactive\s') { break }
        Start-Sleep -Seconds 5
    } while ((Get-Date) -lt $deadline)
    if ("$state" -notmatch '\sactive\s') { throw "$($node.Name) does not have the shared storage active: $state" }
    Write-Host "$($node.Name): shared storage active"
}
Write-Host "`n=== Management access ==="
foreach ($node in $ProxmoxNodes) {
    Invoke-OnNode $node 'harden-node.sh' "10.50.0.1 $($ProxmoxNodes.Ip -join ' ')"
}

ssh @SshOptions "root@$($first.Ip)" "pvecm status | grep -E '^(Name|Nodes|Quorate)'; pvecm nodes"
Assert-Ok 'Reading the cluster state'
