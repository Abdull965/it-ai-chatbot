<#
Installs MetalLB, which gives services in the cluster a real address on the network.

Cloud providers supply a load balancer for you; a cluster on your own machines has none, so a service
of type LoadBalancer would wait forever for an address. MetalLB fills that gap.
Safe to run again.
#>

param(
    [string] $ChartVersion = '0.16.2',
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

helm repo add metallb https://metallb.github.io/metallb --force-update | Out-Null
Assert-Ok 'Adding the MetalLB chart repository'

# MetalLB's speaker has to work directly with each node's network, which Kubernetes only allows
# in a namespace marked as privileged.
kubectl create namespace metallb-system --dry-run=client -o yaml | kubectl apply -f -
Assert-Ok 'Creating the metallb-system namespace'
kubectl label namespace metallb-system pod-security.kubernetes.io/enforce=privileged --overwrite
Assert-Ok 'Labelling the metallb-system namespace'

helm upgrade --install metallb metallb/metallb --namespace metallb-system --version $ChartVersion `
    --values (Join-Path $PSScriptRoot 'metallb\values.yaml') --wait --timeout 5m
Assert-Ok 'MetalLB install'

kubectl apply -f (Join-Path $PSScriptRoot 'metallb\address-pool.yaml')
Assert-Ok 'Applying the address pool'

kubectl get pods -n metallb-system -o wide
