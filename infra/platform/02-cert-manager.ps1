<#
Installs cert-manager and sets up a private certificate authority, so every site in the cluster
can be served over HTTPS with a certificate that is issued and renewed automatically.

Also saves the CA's public certificate to this PC. Tools (and browsers, if you import it) use that
file to check that a site's certificate really came from our CA.
Safe to run again.
#>

param(
    [string] $ChartVersion = 'v1.21.3',
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml",
    [string] $CaCertPath   = "$HOME\.eam\eam-ca.crt"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')

helm repo add jetstack https://charts.jetstack.io --force-update | Out-Null
Assert-Ok 'Adding the cert-manager chart repository'
helm upgrade --install cert-manager jetstack/cert-manager --namespace cert-manager --create-namespace `
    --version $ChartVersion --set crds.enabled=true --wait --timeout 5m
Assert-Ok 'cert-manager install'

kubectl apply -f (Join-Path $PSScriptRoot 'cert-manager\issuers.yaml')
Assert-Ok 'Applying the certificate issuers'
kubectl wait --for=condition=Ready certificate/eam-ca -n cert-manager --timeout=120s
Assert-Ok 'Waiting for the CA certificate'
kubectl wait --for=condition=Ready clusterissuer/eam-ca --timeout=120s
Assert-Ok 'Waiting for the CA issuer'

# Only the public half leaves the cluster. The CA's private key never does.
$encoded = kubectl get secret eam-ca -n cert-manager -o jsonpath='{.data.tls\.crt}'
Assert-Ok 'Reading the CA certificate'
New-Item -ItemType Directory -Force (Split-Path $CaCertPath) | Out-Null
[IO.File]::WriteAllBytes($CaCertPath, [Convert]::FromBase64String($encoded))
Write-Host "CA certificate saved to $CaCertPath"
