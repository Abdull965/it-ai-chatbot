<#
Installs monitoring: Prometheus, Grafana and Alertmanager, with their data on replicated storage.

Grafana is published at https://grafana.eam.test through the cluster's entry point. That name is private,
so this PC needs one line in its hosts file to find it (see infra\README.md).
Safe to run again: the admin password is created once and then kept.
#>

param(
    [string] $ChartVersion = '93.9.0',
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml",
    [string] $PasswordFile = "$HOME\.eam\grafana-admin-password"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update | Out-Null
Assert-Ok 'Adding the monitoring chart repository'
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -
Assert-Ok 'Creating the monitoring namespace'
# Prometheus's node agent reads hardware and network figures straight from each node.
kubectl label namespace monitoring pod-security.kubernetes.io/enforce=privileged --overwrite
Assert-Ok 'Labelling the monitoring namespace'

# A random admin password, kept outside the project. The cluster gets it as a secret.
if (-not (Test-Path $PasswordFile)) {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    New-Item -ItemType Directory -Force (Split-Path $PasswordFile) | Out-Null
    [IO.File]::WriteAllText($PasswordFile, [Convert]::ToBase64String($bytes))
    Write-Host "Created a Grafana admin password at $PasswordFile"
}
# Without this secret Grafana cannot start, and the install below would only report that 15 minutes later.
kubectl create secret generic grafana-admin --namespace monitoring `
    --from-literal=admin-user=admin --from-file=admin-password=$PasswordFile `
    --dry-run=client -o yaml | kubectl apply -f -
Assert-Ok 'Creating the Grafana admin secret'

helm upgrade --install monitoring prometheus-community/kube-prometheus-stack --namespace monitoring `
    --version $ChartVersion --values (Join-Path $PSScriptRoot 'monitoring\values.yaml') --wait --timeout 15m
Assert-Ok 'Monitoring install'

kubectl get pods -n monitoring
kubectl get pvc -n monitoring
