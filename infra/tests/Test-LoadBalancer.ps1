<#
Checks MetalLB beyond the entry point: a new LoadBalancer service gets its own address from the pool,
that address actually answers from this PC, and a service asking for an address outside the pool is refused one.

Creates a throwaway namespace and removes it at the end.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $Namespace  = 'tester-lb',
    [string] $OutsidePool = '10.50.0.250'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

# True if the address is inside the pool MetalLB was configured with.
function Test-InPool([string] $Address) {
    if ($Address -notmatch '^10\.50\.0\.(\d{1,3})$') { return $false }
    $last = [int] $Matches[1]
    $last -ge 200 -and $last -le 220
}

function Get-ServiceAddress([string] $Name) {
    kubectl get svc $Name -n $Namespace -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
}

$manifest = @"
apiVersion: apps/v1
kind: Deployment
metadata: { name: echo }
spec:
  replicas: 1
  selector: { matchLabels: { app: echo } }
  template:
    metadata: { labels: { app: echo } }
    spec:
      containers:
        - name: web
          image: nginx:1.29-alpine
          ports: [ { containerPort: 80 } ]
---
apiVersion: v1
kind: Service
metadata: { name: echo-lb }
spec:
  type: LoadBalancer
  selector: { app: echo }
  ports: [ { port: 80 } ]
---
apiVersion: v1
kind: Service
metadata:
  name: outside-pool
  annotations: { metallb.io/loadBalancerIPs: $OutsidePool }
spec:
  type: LoadBalancer
  selector: { app: echo }
  ports: [ { port: 80 } ]
"@

kubectl create namespace $Namespace | Out-Null
$manifest | kubectl apply -n $Namespace -f - | Out-Null
kubectl rollout status deployment/echo -n $Namespace --timeout=180s | Out-Null

$address = ''
for ($i = 0; $i -lt 30 -and -not $address; $i++) { Start-Sleep 2; $address = Get-ServiceAddress 'echo-lb' }
$entry = kubectl get svc traefik -n kube-system -o jsonpath='{.status.loadBalancer.ingress[0].ip}'

Add-Result 'New service gets an address from the pool' (Test-InPool $address) "address: '$address'"
Add-Result 'Address differs from the entry point' ($address -and $address -ne $entry) "service $address, entry point $entry"

$code = curl.exe -s -o NUL --max-time 10 -w '%{http_code}' "http://$address/"
Add-Result 'Address answers from this PC' ($code -eq '200') "http status $code"

# By now the first service has long had its address, so an empty answer here means refused, not slow.
$outside = Get-ServiceAddress 'outside-pool'
$why = kubectl get events -n $Namespace --field-selector involvedObject.name=outside-pool -o jsonpath='{.items[*].reason}'
Add-Result "Address outside the pool ($OutsidePool) is refused" (-not $outside) "assigned: '$outside', events: $why"

kubectl delete namespace $Namespace --wait=true --timeout=180s | Out-Null
Complete-Test 'loadbalancer-check'
