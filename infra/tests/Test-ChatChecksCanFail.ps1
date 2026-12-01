<#
Shows that four of Test-ChatService.ps1's checks can fail: the network-policy check, the non-root check,
the internet check and the rate-limit check. Each is run against a throwaway
namespace where the property does not hold, and must come out FAIL there. Then the namespace gets a copy
of the live namespace's incoming rules and the network check must flip to BLOCKED.

Also checks from outside the chatbot namespace that a pod elsewhere cannot reach a live chat copy.

Touches nothing in the chatbot namespace. Creates namespace eam-tester-checks and deletes it at the end.
Sends 100 HTTPS requests (20 at a time) to a throwaway site, far fewer than Test-ChatService.ps1.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml",
    [string] $EntryIp    = '10.50.0.200'
)

$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$ns = 'eam-tester-checks'
$liveNs = 'chatbot'
$live = @(kubectl get pods -n $liveNs -l app=chat -o json | ConvertFrom-Json).items
$image = $live[0].spec.containers[0].image

function Invoke-Kubectl-Apply([hashtable] $Object) {
    $Object | ConvertTo-Json -Depth 12 | kubectl apply -f - 2>$null | Out-Null
}

# The same probe as Test-ChatService.ps1 step 7, run in a namespace of our choosing.
function Get-ProbeVerdict([string] $Namespace, [string] $Name, [string] $TargetIp) {
    Invoke-Kubectl-Apply @{
        apiVersion = 'v1'; kind = 'Pod'; metadata = @{ name = $Name; namespace = $Namespace }
        spec = @{ restartPolicy = 'Never'; enableServiceLinks = $false; containers = @(@{
            name = 'probe'; image = $image; imagePullPolicy = 'Never'
            command = @('python', '-c', "import socket`ntry:`n    socket.create_connection(('$TargetIp', 8000), timeout=4); print('OPEN')`nexcept OSError:`n    print('BLOCKED')") }) }
    }
    kubectl wait -n $Namespace --for=jsonpath='{.status.phase}'=Succeeded "pod/$Name" --timeout=90s 2>$null | Out-Null
    $said = "$(kubectl logs -n $Namespace $Name 2>$null)"
    kubectl delete pod $Name -n $Namespace --ignore-not-found --wait=false 2>$null | Out-Null
    $said
}

kubectl create namespace $ns 2>$null | Out-Null
try {
    # A stand-in for a chat copy: same image and label, a plain web server on 8000, no policies at all.
    Invoke-Kubectl-Apply @{
        apiVersion = 'v1'; kind = 'Pod'; metadata = @{ name = 'stand-in'; namespace = $ns; labels = @{ app = 'chat' } }
        spec = @{ enableServiceLinks = $false; containers = @(@{
            name = 'web'; image = $image; imagePullPolicy = 'Never'
            command = @('python', '-m', 'http.server', '8000', '--directory', '/tmp'); ports = @(@{ containerPort = 8000 }) }) }
    }
    # The same pod, but run as root.
    Invoke-Kubectl-Apply @{
        apiVersion = 'v1'; kind = 'Pod'; metadata = @{ name = 'as-root'; namespace = $ns }
        spec = @{ enableServiceLinks = $false; securityContext = @{ runAsUser = 0 }; containers = @(@{
            name = 'idle'; image = $image; imagePullPolicy = 'Never'; command = @('sleep', '600') }) }
    }
    kubectl wait -n $ns --for=condition=Ready pod/stand-in pod/as-root --timeout=90s 2>$null | Out-Null
    $standInIp = kubectl get pod stand-in -n $ns -o jsonpath='{.status.podIP}'

    # Network check, policy absent: the check's rule ("$probe" -eq 'BLOCKED') must be false.
    $open = Get-ProbeVerdict $ns 'probe-open' $standInIp
    Add-Result 'Network check reports FAIL when nothing blocks the service' ($open -eq 'OPEN' -and -not ($open -eq 'BLOCKED')) "probe said: $open"

    # Same, after copying the live namespace's two incoming rules here: it must now say BLOCKED.
    Invoke-Kubectl-Apply @{ apiVersion = 'networking.k8s.io/v1'; kind = 'NetworkPolicy'; metadata = @{ name = 'deny-all-incoming'; namespace = $ns }
        spec = @{ podSelector = @{}; policyTypes = @('Ingress') } }
    $entryRule = kubectl get networkpolicy chat-from-entry-point -n $liveNs -o json | ConvertFrom-Json
    Invoke-Kubectl-Apply @{ apiVersion = 'networking.k8s.io/v1'; kind = 'NetworkPolicy'; metadata = @{ name = 'chat-from-entry-point'; namespace = $ns }
        spec = ($entryRule.spec | ConvertTo-Json -Depth 10 | ConvertFrom-Json) }
    Start-Sleep -Seconds 5
    $blocked = Get-ProbeVerdict $ns 'probe-blocked' $standInIp
    Add-Result 'Network check reports PASS once the live rules are copied in' ($blocked -eq 'BLOCKED') "probe said: $blocked"

    # A pod in another namespace (this one) cannot reach a live chat copy either.
    $cross = Get-ProbeVerdict $ns 'probe-cross' $live[0].status.podIP
    Add-Result 'A pod in another namespace cannot connect to a live chat copy' ($cross -eq 'BLOCKED') "probe said: $cross"

    # Non-root check, run as root: the check's rule ("$uid" -eq '10001') must be false.
    $uid = kubectl exec -n $ns as-root -- id -u
    Add-Result 'Non-root check reports FAIL for a container running as root' ("$uid" -eq '0' -and -not ("$uid" -eq '10001')) "user id $uid"

    # Internet check, no outgoing rule: the same connection attempt as the real check makes must succeed
    # here, which the real check would report as a failure.
    kubectl exec -n $ns stand-in -- python -c "import socket; socket.create_connection(('1.1.1.1', 443), timeout=4)" 2>$null
    $exit = $LASTEXITCODE
    Add-Result 'Internet check reports FAIL when nothing blocks outgoing connections' ($exit -eq 0) "connection attempt exit code $exit (0 means it connected, so the real check would FAIL)"

    # Rate-limit check, no limit: same counting rule as the check, through the same entry point.
    kubectl delete networkpolicy deny-all-incoming chat-from-entry-point -n $ns 2>$null | Out-Null
    Invoke-Kubectl-Apply @{ apiVersion = 'v1'; kind = 'Service'; metadata = @{ name = 'stand-in'; namespace = $ns }
        spec = @{ selector = @{ app = 'chat' }; ports = @(@{ port = 80; targetPort = 8000 }) } }
    Invoke-Kubectl-Apply @{ apiVersion = 'networking.k8s.io/v1'; kind = 'Ingress'; metadata = @{ name = 'stand-in'; namespace = $ns }
        spec = @{ ingressClassName = 'traefik'; rules = @(@{ host = 'checks.tester.eam.test'; http = @{ paths = @(@{ path = '/'; pathType = 'Prefix'
            backend = @{ service = @{ name = 'stand-in'; port = @{ number = 80 } } } }) } }) } }
    Start-Sleep -Seconds 5
    # The entry point sends all plain HTTP to HTTPS, so this goes over HTTPS. The throwaway site has no
    # certificate of ours (Traefik's default one), so certificate checking is off for this host only.
    $codes = curl.exe -s -k -Z --parallel-max 20 --max-time 30 -o NUL -w '%{http_code}\n' --resolve "checks.tester.eam.test:443:$EntryIp" "https://checks.tester.eam.test/?n=[1-100]"
    $limited = @($codes | Where-Object { $_ -eq '429' }).Count
    $served = @($codes | Where-Object { $_ -eq '200' }).Count
    $checkWouldPass = $limited -gt 0 -and $codes -contains '200'
    $other = ($codes | Where-Object { $_ -notin '200', '429' } | Group-Object | ForEach-Object { "$($_.Name) x$($_.Count)" }) -join ', '
    Add-Result 'Rate-limit check reports FAIL when there is no limit' ($served -gt 0 -and -not $checkWouldPass) "100 requests, 20 at a time: $limited refused, $served served, other: $other"
}
finally {
    kubectl delete namespace $ns --wait=true --timeout=120s 2>$null | Out-Null
}

Complete-Test 'chat-checks-can-fail'
