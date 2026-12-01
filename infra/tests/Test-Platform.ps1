<#
Checks that the platform under the chatbot works, end to end. Run it after any change to the platform.

It publishes a throwaway site that keeps its page on replicated storage, then fetches that page over HTTPS
from this PC, checking the certificate against our private CA. One request therefore exercises the load
balancer, the entry point, certificate issuing and storage together. Everything it creates is removed
afterwards, even if the run is interrupted.

The other Test-*.ps1 scripts in this folder look at each part in more depth.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $CaCert     = "$HOME\.eam\eam-ca.crt",
    [string] $Namespace  = 'platform-check'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

# Fetch a private site by name without touching the hosts file: tell curl which address the name lives at.
function Get-Site([string] $HostName, [string] $Address, [string] $Path = '/') {
    # --ssl-no-revoke: Windows also asks whether the certificate has been revoked, and our private CA publishes
    # no revocation list to ask. The certificate is still checked against the CA and against the site's name.
    $body = curl.exe -sS --max-time 10 --ssl-no-revoke --cacert $CaCert --resolve "${HostName}:443:$Address" "https://$HostName$Path" 2>&1
    [pscustomobject]@{ Ok = ($LASTEXITCODE -eq 0); Body = ($body -join "`n") }
}

# True for 10.50.0.200 to 10.50.0.220, the range MetalLB is allowed to hand out.
function Test-InPool([string] $Address) {
    if ($Address -notmatch '^10\.50\.0\.(\d{1,3})$') { return $false }
    $last = [int] $Matches[1]
    $last -ge 200 -and $last -le 220
}

# 1. Every node is up.
$nodes = kubectl get nodes --no-headers
$ready = @($nodes | Where-Object { ($_ -split '\s+')[1] -eq 'Ready' }).Count
Add-Result 'All three nodes Ready' ($ready -eq 3) "$ready of $(@($nodes).Count) Ready"

# 2. The entry point has an address from the load balancer's pool.
$entryIp = kubectl get svc traefik -n kube-system -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
Add-Result 'Entry point has an address from the pool' (Test-InPool $entryIp) "address: $entryIp"

try {
    # 3 and 4. Publish the throwaway site and fetch its page.
    kubectl create namespace $Namespace --dry-run=client -o yaml | kubectl apply -f - | Out-Null
    kubectl apply -n $Namespace -f (Join-Path $PSScriptRoot 'platform-check.yaml') | Out-Null
    kubectl rollout status deployment/check-site -n $Namespace --timeout=240s | Out-Null
    $rolledOut = ($LASTEXITCODE -eq 0)
    kubectl wait --for=condition=Ready certificate/check-site-tls -n $Namespace --timeout=120s | Out-Null
    Add-Result 'A certificate was issued for the new site' ($LASTEXITCODE -eq 0) 'certificate check-site-tls is Ready'

    # This is the check that proves who signed it: curl only accepts a certificate that chains to our CA file.
    $page = Get-Site 'check.eam.test' $entryIp
    Add-Result 'Site served over HTTPS, certificate signed by our CA' ($rolledOut -and $page.Ok -and $page.Body -match 'platform-check-ok') `
        $(if ($page.Ok) { "page says: $($page.Body.Trim())" } else { $page.Body })

    # 5. The site's volume really is kept in three copies and all of them are healthy.
    $volume = kubectl get pvc check-data -n $Namespace -o jsonpath='{.spec.volumeName}'
    $copies = kubectl get volumes.longhorn.io $volume -n longhorn-system -o jsonpath='{.spec.numberOfReplicas}'
    $health = kubectl get volumes.longhorn.io $volume -n longhorn-system -o jsonpath='{.status.robustness}'
    Add-Result 'Storage volume has three healthy copies' ($copies -eq '3' -and $health -eq 'healthy') "copies: $copies, state: $health"
}
finally {
    kubectl delete namespace $Namespace --wait=true --timeout=180s --ignore-not-found | Out-Null
}

# 6. Monitoring answers through the same entry point.
$grafana = Get-Site 'grafana.eam.test' $entryIp '/api/health'
Add-Result 'Grafana reachable over HTTPS' ($grafana.Ok -and $grafana.Body -match '"database"\s*:\s*"ok"') `
    $(if ($grafana.Ok) { 'health endpoint reports database ok' } else { $grafana.Body })

Complete-Test 'platform-check'
