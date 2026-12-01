<#
Checks that data on a Longhorn volume outlives its pod: writes a random value, deletes the pod and forces the
replacement onto a different node, then reads the value back. This is what a database needs from storage.

Creates a throwaway namespace and removes it at the end. Nodes are not touched; only the test's own pod moves.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $Namespace  = 'tester-storage',
    [string] $StorageClass = 'longhorn'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')

$manifest = @"
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: keep }
spec:
  storageClassName: $StorageClass
  accessModes: [ReadWriteOnce]
  resources: { requests: { storage: 1Gi } }
---
apiVersion: apps/v1
kind: Deployment
metadata: { name: holder }
spec:
  replicas: 1
  # The volume attaches to one node at a time, so the old pod must be gone before the new one starts.
  strategy: { type: Recreate }
  selector: { matchLabels: { app: holder } }
  template:
    metadata: { labels: { app: holder } }
    spec:
      containers:
        - name: holder
          image: busybox:1.37
          command: [sleep, '86400']
          volumeMounts: [ { name: keep, mountPath: /keep } ]
      volumes:
        - name: keep
          persistentVolumeClaim: { claimName: keep }
"@

function Get-HolderPod {
    kubectl get pods -n $Namespace -l app=holder --field-selector status.phase=Running `
        -o jsonpath='{.items[0].metadata.name} {.items[0].spec.nodeName}'
}

kubectl create namespace $Namespace | Out-Null
$manifest | kubectl apply -n $Namespace -f - | Out-Null
kubectl rollout status deployment/holder -n $Namespace --timeout=240s | Out-Null
$firstPod, $firstNode = (Get-HolderPod) -split ' '

$value = [guid]::NewGuid().ToString()
kubectl exec -n $Namespace $firstPod -- sh -c "echo $value > /keep/value && sync"
Add-Result 'Value written to the volume' ($LASTEXITCODE -eq 0) "pod $firstPod on $firstNode"

# Keep the replacement off the first node, so the volume has to be re-attached somewhere else.
$patch = '{"spec":{"template":{"spec":{"affinity":{"nodeAffinity":{"requiredDuringSchedulingIgnoredDuringExecution":' +
         '{"nodeSelectorTerms":[{"matchExpressions":[{"key":"kubernetes.io/hostname","operator":"NotIn","values":["' + $firstNode + '"]}]}]}}}}}}}'
# Through a file: Windows PowerShell 5.1 strips the double quotes from JSON passed as an argument.
$patchFile = New-TemporaryFile
[IO.File]::WriteAllText($patchFile, $patch)
$started = Get-Date
kubectl patch deployment holder -n $Namespace --type merge --patch-file $patchFile | Out-Null
Remove-Item $patchFile
# The patch replaces the pod; wait until the old one is really gone so it is not mistaken for the new one.
kubectl wait --for=delete pod/$firstPod -n $Namespace --timeout=180s | Out-Null
kubectl rollout status deployment/holder -n $Namespace --timeout=300s | Out-Null
$moveSeconds = [int] ((Get-Date) - $started).TotalSeconds

$secondPod, $secondNode = (Get-HolderPod) -split ' '
Add-Result 'Replacement pod runs on a different node' ($secondNode -and $secondNode -ne $firstNode) `
    "pod $secondPod on '$secondNode', ready after $moveSeconds s"

$readBack = if ($secondPod) { kubectl exec -n $Namespace $secondPod -- cat /keep/value }
Add-Result 'Value read back after the move is the one written' ("$readBack".Trim() -eq $value) "wrote $value, read '$readBack'"

kubectl delete namespace $Namespace --wait=true --timeout=180s | Out-Null
Complete-Test 'storage-persistence-check'
