<#
Removes two single points of failure and closes the unencrypted way in.

  - Traefik (the entry point) runs on every node instead of one, and redirects plain HTTP to HTTPS.
  - CoreDNS (the cluster's internal name lookup) runs on every node instead of one.

Before this, both ran only on k3s-1: losing that node would have cut off every site and every name lookup.
Safe to run again.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

kubectl apply -f (Join-Path $PSScriptRoot 'traefik\helmchartconfig.yaml')
Assert-Ok 'Applying the Traefik settings'

# k3s picks the change up and re-installs Traefik in the background. Wait until both settings show:
# three copies, and the rule that spreads them across nodes.
function Test-TraefikSettingsApplied {
    $found = kubectl get deployment traefik -n kube-system -o jsonpath='{.spec.replicas} {.spec.template.spec.topologySpreadConstraints[0].topologyKey}'
    $found -eq '3 kubernetes.io/hostname'
}
$deadline = (Get-Date).AddMinutes(3)
while (-not (Test-TraefikSettingsApplied)) {
    if ((Get-Date) -gt $deadline) { throw 'k3s did not apply the Traefik settings within 3 minutes.' }
    Start-Sleep -Seconds 5
}
kubectl rollout status deployment/traefik -n kube-system --timeout=180s
Assert-Ok 'Traefik rollout'

# k3s leaves the CoreDNS copy count alone once set, and its own rules place one copy per node.
kubectl scale deployment coredns -n kube-system --replicas=3
Assert-Ok 'Scaling CoreDNS'
kubectl rollout status deployment/coredns -n kube-system --timeout=180s
Assert-Ok 'CoreDNS rollout'

kubectl get pods -n kube-system -l 'app.kubernetes.io/name=traefik' -o wide
kubectl get pods -n kube-system -l 'k8s-app=kube-dns' -o wide
