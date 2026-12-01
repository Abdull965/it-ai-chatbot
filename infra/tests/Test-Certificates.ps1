<#
Checks the HTTPS set-up in detail: that the certificate a site actually serves was signed by our private CA,
names the site, and will not expire during the project; that the CA file on this PC is the one in the cluster;
that a name we never published is not trusted; and that plain HTTP does not serve the site unencrypted.

Read-only: creates nothing in the cluster.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $CaCert     = "$HOME\.eam\eam-ca.crt",
    [string] $EntryIp    = '10.50.0.200',
    [string] $SiteName   = 'grafana.eam.test',
    # The presentation is in the week of 2027-01-11; nothing may expire before it is over.
    [datetime] $MustLastUntil = '2027-01-31'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$X509 = [Security.Cryptography.X509Certificates.X509Certificate2]

# Opens a TLS connection and returns the certificate the server presents. Trust is judged separately below,
# so the connection itself accepts whatever it is given.
function Get-ServedCertificate([string] $HostName, [string] $Address) {
    $tcp = New-Object Net.Sockets.TcpClient($Address, 443)
    try {
        $acceptAll = [Net.Security.RemoteCertificateValidationCallback] { $true }
        $ssl = New-Object Net.Security.SslStream($tcp.GetStream(), $false, $acceptAll)
        $ssl.AuthenticateAsClient($HostName)
        New-Object $X509 -ArgumentList $ssl.RemoteCertificate
    } finally { $tcp.Close() }
}

# True if the certificate chains up to exactly this CA (not merely to some CA Windows happens to trust).
function Test-SignedBy($Certificate, $Ca) {
    $chain = New-Object Security.Cryptography.X509Certificates.X509Chain
    $chain.ChainPolicy.RevocationMode = 'NoCheck'
    $chain.ChainPolicy.VerificationFlags = 'AllowUnknownCertificateAuthority'
    $chain.ChainPolicy.ExtraStore.Add($Ca) | Out-Null
    $built = $chain.Build($Certificate)
    $root = $chain.ChainElements[$chain.ChainElements.Count - 1].Certificate
    $built -and $root.Thumbprint -eq $Ca.Thumbprint
}

$ca = New-Object $X509 -ArgumentList $CaCert

# 1. The CA file on this PC is the CA the cluster signs with. A stale file would make every check below meaningless.
$clusterCa = kubectl get secret eam-ca -n cert-manager -o jsonpath='{.data.tls\.crt}'
$clusterThumb = if ($clusterCa) { (New-Object $X509 -ArgumentList (, [Convert]::FromBase64String($clusterCa))).Thumbprint }
Add-Result 'CA file on this PC matches the cluster CA' ($clusterThumb -eq $ca.Thumbprint) "file $($ca.Thumbprint), cluster $clusterThumb"

$isCa = ($ca.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.19' }).CertificateAuthority
Add-Result 'CA certificate is marked as a CA and outlives the project' ($isCa -and $ca.NotAfter -gt $MustLastUntil) `
    "subject '$($ca.Subject)', valid until $($ca.NotAfter.ToString('yyyy-MM-dd'))"

# 2. The certificate the site really serves.
try { $served = Get-ServedCertificate $SiteName $EntryIp } catch { $served = $null; $err = $_.Exception.Message }
if ($served) {
    $names = ($served.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.17' }).Format($false)
    Add-Result "Served certificate is signed by our CA" (Test-SignedBy $served $ca) "issuer '$($served.Issuer)'"
    Add-Result "Served certificate names $SiteName" ($names -match "DNS Name=$([regex]::Escape($SiteName))(,|$)") "names: $names"
    Add-Result 'Served certificate is valid now and for 30 more days' `
        ($served.NotBefore -le (Get-Date) -and $served.NotAfter -gt (Get-Date).AddDays(30)) `
        "valid $($served.NotBefore.ToString('yyyy-MM-dd')) to $($served.NotAfter.ToString('yyyy-MM-dd'))"
} else {
    Add-Result 'Served certificate could be read' $false $err
}

# Short-lived site certificates are fine only if cert-manager has scheduled the renewal.
$renewal = kubectl get certificate grafana-tls -n monitoring -o jsonpath='{.status.renewalTime}'
Add-Result 'Site certificate has a renewal scheduled' ([bool] $renewal) "renewal time: $renewal"

# 3. A name nobody published must not get a trusted certificate (Traefik falls back to its own default one).
curl.exe -sS -o NUL --max-time 10 --ssl-no-revoke --cacert $CaCert --resolve "unpublished.eam.test:443:$EntryIp" `
    https://unpublished.eam.test/ 2>$null
Add-Result 'Unpublished name is not trusted' ($LASTEXITCODE -eq 60) "curl exit code $LASTEXITCODE (60 = certificate not trusted)"

# 4. Plain HTTP must not hand out the site unencrypted: either a redirect to https or no answer at all.
$http = curl.exe -s -o NUL --max-time 10 -w '%{http_code} %{redirect_url}' --resolve "${SiteName}:80:$EntryIp" "http://$SiteName/"
$code, $target = "$http" -split ' ', 2
$safe = ($code -eq '000') -or ($code -match '^30[1278]$' -and $target -like "https://$SiteName*")
Add-Result 'Plain HTTP redirects to HTTPS' $safe "http status $code, redirect '$target'"

Complete-Test 'certificates-check'
