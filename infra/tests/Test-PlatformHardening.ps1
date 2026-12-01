<#
Checks the four hardening promises that no other test in this folder looked at, so that a rebuild or a
k3s upgrade that quietly undoes one of them is caught:

  - the entry point (Traefik) and the name lookup (CoreDNS) each run three ready copies, one on each node;
  - secrets are encrypted at rest on every node: k3s says so, and a secret created by this test is stored
    in each node's copy of the database in encrypted form, while a config map with the same text is not
    (which shows the inspection can tell the two apart);
  - Longhorn is the only default storage class, there is no single-node storage class, and a claim that
    names no storage class gets a Longhorn volume with three copies on three different nodes;
  - plain HTTP to a site published by this test, not just Grafana, is redirected to HTTPS.

Creates a throwaway namespace and removes it at the end. Reads the database file on each node read-only.
#>

param(
    [string]   $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string]   $SshKey     = "$HOME\.ssh\eam_cluster",
    [string[]] $NodeIps    = @('10.50.0.11', '10.50.0.12', '10.50.0.13'),
    [string]   $EntryIp    = '10.50.0.200',
    [string]   $Namespace  = 'tester-hardening'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$sshOptions = @('-i', $SshKey, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'LogLevel=ERROR')

# Looks at a node's own copy of the cluster database and reports, for one key and one known plain value:
# how many stored records of the key start with the encryption marker, and how often the plain value
# appears anywhere in the file. Runs on a node.
#
# The database keeps old versions and deletion markers of a key for a while, so a key can appear many times
# and some appearances carry no value at all. Judging by the first appearance alone gave false failures
# (2026-11-23), which is why every appearance is counted and the plain value is searched for file-wide.
$peekScript = @'
import re, sys
d = open('/var/lib/rancher/k3s/server/db/etcd/member/snap/db', 'rb').read()
key, plain = sys.argv[1].encode(), sys.argv[2].encode()
ends = [m.end() for m in re.finditer(re.escape(key), d)]
encrypted = sum(1 for e in ends if b'k8s:enc:aescbc:v1:' in d[e:e + 80])
print('encrypted=%d plain=%d' % (encrypted, d.count(plain)))
'@

function Get-StoredRecord([string] $NodeIp, [string] $Key, [string] $PlainValue) {
    $peekScript | ssh @sshOptions "eam@$NodeIp" "cat > /tmp/tester-peek.py && sudo python3 /tmp/tester-peek.py '$Key' '$PlainValue'; rm -f /tmp/tester-peek.py"
}

function Test-OneCopyPerNode([string] $Deployment, [string] $Selector) {
    $want = kubectl get deployment $Deployment -n kube-system -o jsonpath='{.spec.replicas}'
    $ready = kubectl get deployment $Deployment -n kube-system -o jsonpath='{.status.readyReplicas}'
    $nodes = @(kubectl get pods -n kube-system -l $Selector --field-selector status.phase=Running -o jsonpath='{.items[*].spec.nodeName}' |
        ForEach-Object { $_ -split ' ' } | Where-Object { $_ } | Sort-Object -Unique)
    Add-Result "$Deployment runs three ready copies, one per node" ($want -eq '3' -and $ready -eq '3' -and $nodes.Count -eq 3) `
        "wanted $want, ready $ready, on nodes: $($nodes -join ', ')"
}

# 1. Entry point and name lookup on every node.
Test-OneCopyPerNode 'traefik' 'app.kubernetes.io/name=traefik'
Test-OneCopyPerNode 'coredns' 'k8s-app=kube-dns'

# 2. Storage classes as cluster-wide settings.
$classes = @(kubectl get storageclass --no-headers -o custom-columns=N:.metadata.name,P:.provisioner,D:'.metadata.annotations.storageclass\.kubernetes\.io/is-default-class' |
    Where-Object { $_ } | ForEach-Object { $n, $p, $d = $_ -split '\s+'; [pscustomobject]@{ Name = $n; Provisioner = $p; Default = ($d -eq 'true') } })
$defaults = @($classes | Where-Object Default | ForEach-Object Name)
$foreign = @($classes | Where-Object { $_.Provisioner -ne 'driver.longhorn.io' } | ForEach-Object Name)
Add-Result 'Longhorn is the only default storage class' ($defaults.Count -eq 1 -and $defaults[0] -eq 'longhorn') "default: $($defaults -join ', ')"
Add-Result 'No storage class outside Longhorn' ($classes.Count -gt 0 -and $foreign.Count -eq 0) `
    "classes: $(($classes | ForEach-Object { "$($_.Name) ($($_.Provisioner))" }) -join ', ')"

# 3. k3s's own view of encryption on every node.
foreach ($ip in $NodeIps) {
    $status = ssh @sshOptions "eam@$ip" 'sudo k3s secrets-encrypt status'
    Add-Result "k3s reports secrets encryption on $ip" ("$status" -match 'Encryption Status: Enabled' -and "$status" -match 'All hashes match') `
        (($status | Select-Object -First 1) -join '')
}

$marker = "tester-plaintext-$([guid]::NewGuid().ToString('N'))"
$site = "tester-hardening.eam.test"
$manifest = @"
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: no-class }
spec: { accessModes: [ReadWriteOnce], resources: { requests: { storage: 1Gi } } }
---
apiVersion: apps/v1
kind: Deployment
metadata: { name: web }
spec:
  selector: { matchLabels: { app: web } }
  template:
    metadata: { labels: { app: web } }
    spec:
      containers:
        - name: web
          image: busybox:1.37
          command: [sh, -c, 'echo tester-hardening-ok > /www/index.html && httpd -f -p 8080 -h /www']
          readinessProbe: { tcpSocket: { port: 8080 }, periodSeconds: 2 }
          volumeMounts: [ { name: data, mountPath: /www } ]
      volumes: [ { name: data, persistentVolumeClaim: { claimName: no-class } } ]
---
apiVersion: v1
kind: Service
metadata: { name: web }
spec:
  selector: { app: web }
  ports: [ { port: 8080 } ]
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: { name: web }
spec:
  rules:
    - host: $site
      http: { paths: [ { path: /, pathType: Prefix, backend: { service: { name: web, port: { number: 8080 } } } } ] }
"@

try {
    kubectl create namespace $Namespace | Out-Null
    # The secret and the control hold different values, so finding one in plain text says nothing about the other.
    $secretValue  = "$marker-secret"
    $controlValue = "$marker-control"
    kubectl create secret generic encryption-probe -n $Namespace --from-literal=value=$secretValue | Out-Null
    kubectl create configmap encryption-control -n $Namespace --from-literal=value=$controlValue | Out-Null
    $manifest | kubectl apply -n $Namespace -f - | Out-Null

    # 4. Each node's database copy: the secret is ciphertext, the control is readable.
    Start-Sleep 3   # let the write reach every member's file
    foreach ($ip in $NodeIps) {
        $secret = Get-StoredRecord $ip "/registry/secrets/$Namespace/encryption-probe" $secretValue
        $control = Get-StoredRecord $ip "/registry/configmaps/$Namespace/encryption-control" $controlValue
        # The secret must be stored encrypted and its value must appear nowhere in the file.
        # The config map is the control: it is not a secret, so its value must be readable. If it were not,
        # this check would be unable to tell "encrypted" from "could not read the file".
        $secretOk  = ("$secret" -match 'encrypted=([1-9]\d*) plain=0$')
        $controlOk = ("$control" -match 'plain=([1-9]\d*)$')
        Add-Result "New secret stored encrypted on $ip" ($secretOk -and $controlOk) "secret: $secret; control config map: $control"
    }

    # 5. The claim with no storage class.
    kubectl rollout status deployment/web -n $Namespace --timeout=240s | Out-Null
    $class = kubectl get pvc no-class -n $Namespace -o jsonpath='{.spec.storageClassName}'
    $volume = kubectl get pvc no-class -n $Namespace -o jsonpath='{.spec.volumeName}'
    $copies = kubectl get volumes.longhorn.io $volume -n longhorn-system -o jsonpath='{.spec.numberOfReplicas}' 2>$null
    $replicaNodes = @(kubectl get replicas.longhorn.io -n longhorn-system -l "longhornvolume=$volume" -o jsonpath='{.items[*].spec.nodeID}' 2>$null |
        ForEach-Object { $_ -split ' ' } | Where-Object { $_ } | Sort-Object -Unique)
    $health = kubectl get volumes.longhorn.io $volume -n longhorn-system -o jsonpath='{.status.robustness}' 2>$null
    Add-Result 'Claim without a storage class gets Longhorn, three copies on three nodes' `
        ($class -eq 'longhorn' -and $copies -eq '3' -and $replicaNodes.Count -eq 3 -and $health -eq 'healthy') `
        "class '$class', copies $copies, on: $($replicaNodes -join ', '), state: $health"

    # 6. Redirect for a site of our own. Traefik picks up a new ingress within a few seconds.
    $deadline = (Get-Date).AddSeconds(30)
    do {
        $https = curl.exe -sk --max-time 5 --resolve "${site}:443:$EntryIp" "https://$site/" 2>$null
        if ("$https" -match 'tester-hardening-ok') { break }
        Start-Sleep 2
    } while ((Get-Date) -lt $deadline)
    $http = curl.exe -s -o NUL --max-time 10 -w '%{http_code} %{redirect_url}' --resolve "${site}:80:$EntryIp" "http://$site/a/b?c=1"
    $code, $target = "$http" -split ' ', 2
    Add-Result 'Plain HTTP to a new site redirects to the same address over HTTPS' `
        ("$https" -match 'tester-hardening-ok' -and $code -in '301', '308' -and $target -eq "https://$site/a/b?c=1") `
        "https page: '$("$https".Trim())'; http status $code, redirect '$target'"
}
finally {
    kubectl delete namespace $Namespace --wait=true --timeout=180s --ignore-not-found | Out-Null
}

Complete-Test 'platform-hardening-check'
