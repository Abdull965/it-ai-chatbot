<#
Puts the entry point (Traefik) and the internal name lookup (CoreDNS) back to one copy per node.

After a node has been away, two copies can end up sharing a node. Kubernetes never moves a running copy
by itself. This removes one surplus copy at a time; the placement rules on each service then force the
replacement onto the node that has none. Safe to run at any time: it does nothing if the spread is already even.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
$kube = @('--kubeconfig', $Kubeconfig, '-n', 'kube-system')

$services = @(
    @{ Deployment = 'traefik'; Selector = 'app.kubernetes.io/name=traefik' }
    @{ Deployment = 'coredns'; Selector = 'k8s-app=kube-dns' }
)

# The name of one running copy that shares its node with another copy, or nothing if every copy is alone.
function Find-SurplusCopy([string] $Selector) {
    # Ask for exactly the two fields needed. Reading them out of the normal table goes wrong as soon as
    # a copy has restarted, because the restart column then contains spaces.
    $pods = kubectl @kube get pods -l $Selector --field-selector=status.phase=Running `
        -o custom-columns='NAME:.metadata.name,NODE:.spec.nodeName' --no-headers |
        ForEach-Object { $parts = $_ -split '\s+'; [pscustomobject]@{ Name = $parts[0]; Node = $parts[1] } }
    $crowded = $pods | Group-Object Node | Where-Object Count -gt 1 | Select-Object -First 1
    if ($crowded) { $crowded.Group[0].Name }
}

foreach ($service in $services) {
    # Three copies can need at most two moves. The limit stops this looping forever if placement is impossible.
    foreach ($attempt in 1..3) {
        $surplus = Find-SurplusCopy $service.Selector
        if (-not $surplus) { break }
        Write-Host "$($service.Deployment): moving $surplus off a node that has two copies"
        kubectl @kube delete pod $surplus --wait=true --timeout=120s
        Assert-Ok "Removing $surplus"
        kubectl @kube rollout status deployment/$($service.Deployment) --timeout=180s
        Assert-Ok "Waiting for $($service.Deployment)"
    }
    if (Find-SurplusCopy $service.Selector) { throw "$($service.Deployment) still has two copies on one node." }
}
