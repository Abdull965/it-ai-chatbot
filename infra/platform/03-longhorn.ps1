<#
Installs Longhorn, the storage layer that survives a node failing.

Without it, a database's files live on one node's disk and disappear with that node.
Longhorn needs open-iscsi on every node; the VM first-boot settings install it.
Safe to run again.
#>

param(
    [string] $ChartVersion = '1.13.0',
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

helm repo add longhorn https://charts.longhorn.io --force-update | Out-Null
Assert-Ok 'Adding the Longhorn chart repository'

# Longhorn manages disks on the nodes directly, which needs a privileged namespace.
kubectl create namespace longhorn-system --dry-run=client -o yaml | kubectl apply -f -
Assert-Ok 'Creating the longhorn-system namespace'
kubectl label namespace longhorn-system pod-security.kubernetes.io/enforce=privileged --overwrite
Assert-Ok 'Labelling the longhorn-system namespace'

# Longhorn's link to monitoring is a kind of object that only exists once monitoring is installed, and
# monitoring needs storage first. So on a build from nothing this runs twice: without the link, then
# again after 04-monitoring.ps1, which adds it. (Found on 2026-11-25: a from-nothing build failed here.)
$monitoringInstalled = [bool] (kubectl get crd servicemonitors.monitoring.coreos.com --ignore-not-found -o name)
Assert-Ok 'Checking whether monitoring is installed'
if (-not $monitoringInstalled) { Write-Host 'Monitoring is not installed yet: run this script again after 04-monitoring.ps1 so that storage health is watched.' }

helm upgrade --install longhorn longhorn/longhorn --namespace longhorn-system --version $ChartVersion `
    --values (Join-Path $PSScriptRoot 'longhorn\values.yaml') `
    --set "metrics.serviceMonitor.enabled=$("$monitoringInstalled".ToLower())" --wait --timeout 10m
Assert-Ok 'Longhorn install'

kubectl apply -f (Join-Path $PSScriptRoot 'longhorn\allow-metrics.yaml')
Assert-Ok 'Allowing monitoring to read Longhorn metrics'

kubectl get storageclass
kubectl get nodes.longhorn.io -n longhorn-system
