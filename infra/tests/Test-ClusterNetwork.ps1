<#
Checks the network inside the cluster: one small web server per node, then every pod resolves cluster names
and fetches a page from every other pod, including across nodes. Finally a deny-all network policy is applied
and the same requests must stop working, which shows network policies are enforced (the chatbot relies
on them to keep services apart) and that the probe is able to fail.

Creates a throwaway namespace and removes it at the end.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $Namespace  = 'tester-network'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

# Each pod serves a page containing the name of the node it runs on.
$manifest = @"
apiVersion: apps/v1
kind: DaemonSet
metadata: { name: mesh }
spec:
  selector: { matchLabels: { app: mesh } }
  template:
    metadata: { labels: { app: mesh } }
    spec:
      containers:
        - name: web
          image: busybox:1.37
          env: [ { name: NODE, valueFrom: { fieldRef: { fieldPath: spec.nodeName } } } ]
          command: [sh, -c, 'mkdir -p /www && echo "served-by-`$NODE" > /www/index.html && httpd -f -p 8080 -h /www']
          # Without this the pod counts as ready before the web server listens, and the first request can race it.
          readinessProbe: { tcpSocket: { port: 8080 }, periodSeconds: 2 }
---
apiVersion: v1
kind: Service
metadata: { name: mesh }
spec:
  selector: { app: mesh }
  ports: [ { port: 8080 } ]
"@

$denyAll = @"
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: deny-all }
spec:
  podSelector: {}
  policyTypes: [Ingress]
"@

# Asks every pod to fetch every pod's page. Returns one line per pair.
function Invoke-AllPairs($Pods) {
    foreach ($from in $Pods) {
        foreach ($to in $Pods) {
            $page = kubectl exec -n $Namespace $from.Name -- wget -qO- -T 5 "http://$($to.Ip):8080/" 2>$null
            [pscustomobject]@{ From = $from.Node; To = $to.Node; Ok = ("$page".Trim() -eq "served-by-$($to.Node)") }
        }
    }
}

kubectl create namespace $Namespace | Out-Null
$manifest | kubectl apply -n $Namespace -f - | Out-Null
kubectl rollout status daemonset/mesh -n $Namespace --timeout=180s | Out-Null

$pods = kubectl get pods -n $Namespace -l app=mesh --no-headers -o custom-columns=N:.metadata.name,NODE:.spec.nodeName,IP:.status.podIP |
    Where-Object { $_ } | ForEach-Object { $n, $node, $ip = $_ -split '\s+'; [pscustomobject]@{ Name = $n; Node = $node; Ip = $ip } }
$nodes = @($pods.Node | Sort-Object -Unique)
Add-Result 'One test pod on each of three nodes' ($nodes.Count -eq 3) "nodes: $($nodes -join ', ')"

# 'rollout status' returns before every node's kube-proxy has written the rules for the new service. A
# connection opened in that gap (about the first second) hangs for its whole timeout, even after the rules
# arrive, so the first by-name request used to fail and look like a DNS fault. Wait for the service on each
# node first, using its address so DNS is not involved, and report how long that took.
$clusterIp = kubectl get svc mesh -n $Namespace -o jsonpath='{.spec.clusterIP}'
$serviceWait = [Diagnostics.Stopwatch]::StartNew()
foreach ($p in $pods) {
    do { $page = kubectl exec -n $Namespace $p.Name -- wget -qO- -T 2 "http://${clusterIp}:8080/" 2>$null }
    until ("$page" -match '^served-by-' -or $serviceWait.Elapsed.TotalSeconds -gt 30)
}
Add-Result 'New service reachable by address from every node within 30 s' ($serviceWait.Elapsed.TotalSeconds -le 30) `
    ("{0:N1} s after rollout" -f $serviceWait.Elapsed.TotalSeconds)

# DNS: a built-in name and the test's own service name, from every pod.
$dnsFailed = @()
foreach ($p in $pods) {
    $a = kubectl exec -n $Namespace $p.Name -- nslookup kubernetes.default.svc.cluster.local 2>$null
    if (-not (($LASTEXITCODE -eq 0) -and ("$a" -match 'Address:\s*10\.43\.'))) { $dnsFailed += "$($p.Node): lookup" }
    $b = kubectl exec -n $Namespace $p.Name -- wget -qO- -T 5 "http://mesh.$Namespace.svc.cluster.local:8080/" 2>$null
    if ("$b" -notmatch '^served-by-') { $dnsFailed += "$($p.Node): service by name" }
}
Add-Result 'Every pod resolves cluster names and reaches a service by name' (@($pods).Count -eq 3 -and $dnsFailed.Count -eq 0) `
    "$(@($pods).Count) pods; failed: $($dnsFailed -join ', ')"

$open = @(Invoke-AllPairs $pods)
$crossOpen = @($open | Where-Object { $_.From -ne $_.To })
$failed = @($open | Where-Object { -not $_.Ok } | ForEach-Object { "$($_.From)->$($_.To)" })
Add-Result 'Every pod reaches every pod, across nodes' ($open.Count -eq 9 -and $failed.Count -eq 0) `
    "$(@($open | Where-Object Ok).Count) of $($open.Count) pairs ok ($($crossOpen.Count) cross-node); failed: $($failed -join ' ')"

$denyAll | kubectl apply -n $Namespace -f - | Out-Null
Start-Sleep 5   # the policy is programmed into each node's firewall shortly after it is created
$closed = @(Invoke-AllPairs $pods | Where-Object { $_.From -ne $_.To })
$leaked = @($closed | Where-Object Ok | ForEach-Object { "$($_.From)->$($_.To)" })
Add-Result 'Deny-all network policy blocks cross-node traffic' ($closed.Count -eq 6 -and $leaked.Count -eq 0) `
    "$($closed.Count - $leaked.Count) of $($closed.Count) cross-node pairs blocked; still open: $($leaked -join ' ')"

kubectl delete namespace $Namespace --wait=true --timeout=180s | Out-Null
Complete-Test 'cluster-network-check'
