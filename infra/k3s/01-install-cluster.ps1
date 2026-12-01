<#
Turns the three virtual machines into one Kubernetes cluster, then points kubectl on this PC at it.

All three nodes run the control plane, so the cluster keeps working if any one of them is lost.

    .\01-install-cluster.ps1 -NewCluster    # first time only: start a brand-new cluster
    .\01-install-cluster.ps1                # any later run: add or re-add nodes to the existing cluster

Without -NewCluster the script never starts a cluster; a node can only join one that is already answering.
That is deliberate. Starting a second cluster beside an existing one leaves two halves that each believe
they are the real cluster. Safe to run again: a node that already runs k3s is left alone.
#>

param(
    [switch] $NewCluster,
    # The version and its installer's checksum belong together: change both when upgrading.
    [string] $K3sVersion      = 'v1.37.2+k3s1',
    [string] $InstallerSha256 = 'ed01f89fd977bf20ac1516bbebf8370bf3ddbaa55dac8aba610956a4c78cc00b',
    [string] $SshKey          = "$HOME\.ssh\eam_cluster",
    [string] $SecretsDir      = "$HOME\.eam",       # outside the project, so secrets cannot reach Git
    [string] $Kubeconfig      = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

$nodes = @(
    @{ Name = 'k3s-1'; Ip = '10.50.0.11' }
    @{ Name = 'k3s-2'; Ip = '10.50.0.12' }
    @{ Name = 'k3s-3'; Ip = '10.50.0.13' }
)
# accept-new: a freshly built node is unknown to SSH, so its identity is recorded on first contact.
# After that, a node whose identity changes is refused. The nodes sit on a private network that only this PC is on.
$sshOptions = @('-i', $SshKey, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=10', '-o', 'LogLevel=ERROR')

# The address of a node whose k3s server is answering, or nothing if none is.
function Find-RunningServer([string] $ExceptIp) {
    foreach ($node in $nodes) {
        if ($node.Ip -eq $ExceptIp) { continue }
        $answer = curl.exe -sk --max-time 3 "https://$($node.Ip):6443/ping"
        if ($answer -eq 'pong') { return $node.Ip }
    }
}

# Nodes may still be starting (after the PC restarts, say), so "nobody answers" is only believed after a minute.
function Wait-ForRunningServer([string] $ExceptIp) {
    $deadline = (Get-Date).AddSeconds(60)
    do {
        $server = Find-RunningServer -ExceptIp $ExceptIp
        if ($server) { return $server }
        Start-Sleep -Seconds 5
    } while ((Get-Date) -lt $deadline)
}

# True if a node already holds a cluster's database on disk, whether or not its k3s is running right now.
function Test-HoldsClusterData([string] $Ip) {
    $ErrorActionPreference = 'Continue'     # an unreachable node is an expected answer here, not a failure
    ssh @sshOptions "eam@$Ip" 'sudo test -d /var/lib/rancher/k3s/server/db' 2>$null
    $LASTEXITCODE -eq 0
}

function Get-NodeRole($Node) {
    $server = Find-RunningServer -ExceptIp $Node.Ip
    if (-not $server -and -not $NewCluster) { $server = Wait-ForRunningServer -ExceptIp $Node.Ip }
    if ($server) { return @{ Role = 'join'; Server = $server } }

    if (-not $NewCluster) {
        throw "No running server for $($Node.Name) to join. Start the other nodes first. Use -NewCluster only when building from nothing."
    }
    if ($Node.Name -ne $nodes[0].Name) {
        throw "$($Node.Name) found no server to join, although the first node should be up by now."
    }
    # Last guard before starting a cluster: no node may already be holding one.
    foreach ($other in $nodes) {
        if (Test-HoldsClusterData $other.Ip) {
            throw "$($other.Name) already holds cluster data, so a new cluster will not be started. Start that node, or remove it first."
        }
    }
    @{ Role = 'first'; Server = '' }
}

# One shared secret lets nodes prove they belong to this cluster. Created once and reused on later runs.
New-Item -ItemType Directory -Force $SecretsDir | Out-Null
$tokenFile = Join-Path $SecretsDir 'k3s-token'
if (-not (Test-Path $tokenFile)) {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    [IO.File]::WriteAllText($tokenFile, $token)
    Write-Host "Created a new cluster token at $tokenFile"
}

# One node at a time: each has to be up before the next can join it.
foreach ($node in $nodes) {
    $plan = Get-NodeRole $node
    Write-Host "`n=== $($node.Name): $($plan.Role) $($plan.Server) ==="
    $target = "eam@$($node.Ip)"
    scp @sshOptions $tokenFile "${target}:/tmp/k3s-token"
    Assert-Ok "Copying the cluster token to $($node.Name)"
    scp @sshOptions (Join-Path $PSScriptRoot 'install-node.sh') "${target}:/tmp/install-node.sh"
    Assert-Ok "Copying the install script to $($node.Name)"

    ssh @sshOptions $target "sudo bash /tmp/install-node.sh $($plan.Role) $($node.Ip) '$K3sVersion' $InstallerSha256 $($plan.Server) && rm -f /tmp/install-node.sh"
    Assert-Ok "k3s install on $($node.Name)"
}

# Fetch the admin credentials from any node that answers. The copy on a node says 127.0.0.1,
# which only makes sense on the node itself, so it is replaced with that node's address.
$source = Find-RunningServer
if (-not $source) { throw 'No node is answering after the install.' }
New-Item -ItemType Directory -Force (Split-Path $Kubeconfig) | Out-Null
$config = ssh @sshOptions "eam@$source" 'sudo cat /etc/rancher/k3s/k3s.yaml'
Assert-Ok "Reading the kubeconfig from $source"
$config = ($config -join "`n") -replace 'https://127\.0\.0\.1:6443', "https://${source}:6443"
[IO.File]::WriteAllText($Kubeconfig, $config)
Write-Host "`nCluster credentials saved to $Kubeconfig"

# The job is only done if this one cluster has all three nodes. Anything else means nodes ended up apart.
kubectl --kubeconfig $Kubeconfig wait --for=condition=Ready nodes --all --timeout=180s
Assert-Ok 'Waiting for all nodes to be Ready'
$count = @(kubectl --kubeconfig $Kubeconfig get nodes --no-headers).Count
if ($count -ne $nodes.Count) { throw "The cluster has $count nodes, expected $($nodes.Count)." }
kubectl --kubeconfig $Kubeconfig get nodes -o wide
