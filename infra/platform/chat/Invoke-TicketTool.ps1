<#
Runs the IT staff's ticket tool against the cluster's database and prints what it says.

    .\Invoke-TicketTool.ps1 list
    .\Invoke-TicketTool.ps1 show IT-7K3F-Q9XD
    .\Invoke-TicketTool.ps1 close IT-7K3F-Q9XD

It starts a short-lived pod from the chat service's own image with the staff login (tickets only),
waits for it to finish and removes it. The chat service's pods cannot be used for this: their login
can add a ticket and cannot read one. A stand-in for a real service desk system with staff sign-in.
#>

param(
    [Parameter(Mandatory, Position = 0)] [ValidateSet('list', 'show', 'close', 'purge')] [string] $Command,
    [Parameter(Position = 1)] [ValidatePattern('^[A-Za-z0-9-]{1,40}$')] [string] $Reference,
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$env:KUBECONFIG = $Kubeconfig
$image = kubectl get deployment chat -n chatbot -o jsonpath='{.spec.template.spec.containers[0].image}'
if (-not $image) { Write-Error 'Could not find the chat service in the cluster: either the cluster did not answer or the service is not installed.'; exit 1 }

$name = "ticket-tool-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$arguments = @('python', '-m', 'chat.tickets', $Command) + @($Reference | Where-Object { $_ })
$pod = @{
    apiVersion = 'v1'; kind = 'Pod'
    metadata   = @{ name = $name; namespace = 'chatbot'; labels = @{ app = 'ticket-tool'; 'chatbot/db-access' = 'true' } }
    spec       = @{
        restartPolicy = 'Never'; automountServiceAccountToken = $false; enableServiceLinks = $false
        securityContext = @{ runAsNonRoot = $true; runAsUser = 10001; seccompProfile = @{ type = 'RuntimeDefault' } }
        containers = @(@{
            name = 'tool'; image = $image; imagePullPolicy = 'Never'
            # A pod that started a second ago can have its first connection refused, and the tool does
            # not retry, so give the cluster's network rules a moment to learn about it.
            command = @('sh', '-c', 'sleep 4; exec "$@"', 'tool') + $arguments
            env = @(
                @{ name = 'DATABASE_URL'; valueFrom = @{ secretKeyRef = @{ name = 'chatbot-db-ticket-staff'; key = 'uri' } } }
                @{ name = 'PGSSLMODE'; value = 'verify-full' }
                @{ name = 'PGSSLROOTCERT'; value = '/etc/chatbot-db-ca/ca.crt' }
            )
            volumeMounts = @(@{ name = 'db-ca'; mountPath = '/etc/chatbot-db-ca'; readOnly = $true })
            securityContext = @{ allowPrivilegeEscalation = $false; readOnlyRootFilesystem = $true; capabilities = @{ drop = @('ALL') } }
            resources = @{ requests = @{ cpu = '20m'; memory = '64Mi' }; limits = @{ memory = '192Mi' } }
        })
        volumes = @(@{ name = 'db-ca'; secret = @{ secretName = 'chatbot-db-ca'; items = @(@{ key = 'ca.crt'; path = 'ca.crt' }) } })
    }
}

try {
    $pod | ConvertTo-Json -Depth 10 | kubectl apply -f - | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Error 'The ticket tool could not be started.'; exit 1 }
    $phase = ''
    foreach ($attempt in 1..60) {
        $phase = kubectl get pod $name -n chatbot -o jsonpath='{.status.phase}'
        if ($phase -in 'Succeeded', 'Failed') { break }
        Start-Sleep -Seconds 1
    }
    kubectl logs $name -n chatbot
    if ($phase -ne 'Succeeded') { Write-Error "The ticket tool did not finish cleanly (pod $phase)."; exit 1 }
}
finally {
    kubectl delete pod $name -n chatbot --ignore-not-found --wait=false | Out-Null
}
