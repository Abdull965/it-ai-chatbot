<#
Builds the chat service into a container image and runs it in the cluster: three copies behind the HTTPS
entry point at https://chat.eam.test, plus a daily job that deletes tickets more than 90 days old.

There is no image registry in this proof of concept. The image is built on the storage machine (which
has the build tool), then copied to each Kubernetes node and loaded there. A node that is ever rebuilt
from nothing needs this script run again before it can run a copy.

The image's name carries a checksum of the service's source, so an unchanged service is not rebuilt
and a changed one always gets a new name. Run with your normal account. Safe to run again.

For answers, the cluster must also be able to reach the AI model on this PC: run
host\01-open-model-to-cluster.ps1 once, as administrator. Without it the page loads and tickets work,
and a question gets the service's own "not available at the moment" message.
#>

param(
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
. (Join-Path $PSScriptRoot '..\proxmox\nodes.ps1')

$service = Join-Path $PSScriptRoot '..\..\services\chat'
$builder = "eam@$($StorageVm.Ip)"

# Everything that goes into the image, and nothing else (no tests, no virtual environment).
$inputs = @(Get-Item (Join-Path $service 'Containerfile'), (Join-Path $service 'pyproject.toml'), (Join-Path $service 'requirements.lock')) +
          @(Get-ChildItem (Join-Path $service 'src') -Recurse -File | Where-Object { $_.FullName -notmatch '\\__pycache__\\|\.egg-info\\' })
$hashes = $inputs | Sort-Object FullName | ForEach-Object { (Get-FileHash $_.FullName -Algorithm SHA256).Hash }
$sha    = [Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::ASCII.GetBytes($hashes -join ''))
$tag    = -join ($sha[0..5] | ForEach-Object { $_.ToString('x2') })
$image  = "localhost/eam/chat:$tag"
Write-Host "Image for this version of the service: $image"

# grep's own exit codes are 0 (found) and 1 (not found). Anything else means the node could not be asked,
# and guessing "not there" would hide that behind a later, less clear failure.
function Test-NodeHasImage([string] $Ip) {
    ssh @SshOptions "eam@$Ip" "sudo k3s ctr -n k8s.io images ls -q | grep -qx '$image'"
    if ($LASTEXITCODE -gt 1) { throw "Could not reach the Kubernetes node at $Ip to see whether it has the image. All three nodes must be up to install the chat service." }
    $LASTEXITCODE -eq 0
}

$nodesWithout = @($ProxmoxNodes | Where-Object { -not (Test-NodeHasImage $_.Guest.Ip) })
if ($nodesWithout) {
    Write-Host "Building on $($StorageVm.Name) ..."
    $context = "/srv/chat-build-$tag"
    # The build tool is installed here if it is missing. It used to arrive only as a side effect of
    # making the Proxmox installer discs; on the rebuild of 2026-11-29 the discs already existed, that
    # step was skipped, and this one failed with "podman: command not found". A new machine may still
    # be running its own first updates, so the install waits up to five minutes for them to finish.
    ssh @SshOptions $builder "command -v podman >/dev/null || (sudo apt-get -o DPkg::Lock::Timeout=300 update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -qq podman >/dev/null)"
    Assert-Ok 'Installing the build tool on the storage machine'
    ssh @SshOptions $builder "sudo rm -rf $context && sudo install -d -o eam $context"
    Assert-Ok 'Preparing the build folder'
    $staging = Join-Path $env:TEMP "eam-chat-build-$PID"
    try {
        New-Item -ItemType Directory -Force $staging | Out-Null
        foreach ($file in $inputs) {
            $relative = $file.FullName.Substring((Resolve-Path $service).Path.Length + 1)
            $target = Join-Path $staging $relative
            New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
            Copy-Item $file.FullName $target
        }
        scp @SshOptions -r "$staging\*" "${builder}:$context/"
        Assert-Ok 'Copying the service source to the storage machine'

        $archive = "/srv/chat-$tag.tar"
        ssh @SshOptions $builder "sudo podman build -q -t $image -f $context/Containerfile $context && sudo podman save -o $archive $image && sudo chown eam $archive && sudo rm -rf $context"
        Assert-Ok 'Building the image'
        $local = Join-Path $staging "chat-$tag.tar"
        scp @SshOptions "${builder}:$archive" $local
        Assert-Ok 'Fetching the image'

        foreach ($node in $nodesWithout) {
            $guest = "eam@$($node.Guest.Ip)"
            scp @SshOptions $local "${guest}:/tmp/chat-$tag.tar"
            Assert-Ok "Copying the image to $($node.Guest.Name)"
            ssh @SshOptions $guest "sudo k3s ctr -n k8s.io images import /tmp/chat-$tag.tar >/dev/null && rm -f /tmp/chat-$tag.tar"
            Assert-Ok "Loading the image on $($node.Guest.Name)"
            Write-Host "$($node.Guest.Name) has the image."
        }
    }
    finally {
        Remove-Item $staging -Recurse -Force -ErrorAction SilentlyContinue
        # Whatever happened, nothing of this build stays on the storage machine: not the folder, the
        # archive or the built image (the Python base image is kept, to save fetching it again).
        & { $ErrorActionPreference = 'Continue'; ssh @SshOptions $builder "sudo rm -rf /srv/chat-build-$tag /srv/chat-$tag.tar; sudo podman rmi -f $image >/dev/null 2>&1" }
    }
} else {
    Write-Host 'Every node already has this image.'
}

# The tables, made by a short job under the owner's login. The service itself cannot create them.
kubectl delete job chat-schema -n chatbot --ignore-not-found --wait=true | Out-Null
Assert-Ok 'Clearing an earlier run of the table job'
(Get-Content (Join-Path $PSScriptRoot 'chat\schema-job.yaml') -Raw).Replace('{{IMAGE}}', $image) | kubectl apply -f - | Out-Null
Assert-Ok 'Starting the job that creates the tables'
kubectl wait --for=condition=complete job/chat-schema -n chatbot --timeout=180s | Out-Null
# The result is kept before the log is fetched: fetching it succeeds and would hide the failure.
$tablesMade = $LASTEXITCODE
if ($tablesMade -ne 0) {
    kubectl logs job/chat-schema -n chatbot --tail=20
    throw 'Creating the tables failed. The last lines of the job''s log are above.'
}

# What each login may do. Given as the administrator, on the main copy, once the operator has made
# the logins (it does so a few seconds after 06-database.ps1 names them).
$primary = kubectl get cluster chatbot-db -n chatbot -o jsonpath='{.status.currentPrimary}'
Assert-Ok 'Finding the main database copy'
$loginsReady = $false
foreach ($attempt in 1..24) {
    $count = "select count(*) from pg_roles where rolname in ('chat_web', 'ticket_staff', 'backup_reader')" |
        kubectl exec -i -n chatbot $primary -c postgres -- psql -U postgres -d chatbot -At -f -
    if ("$count".Trim() -eq '3') { $loginsReady = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $loginsReady) { throw 'The database logins chat_web, ticket_staff and backup_reader do not all exist after two minutes. Run 06-database.ps1 first.' }
Get-Content (Join-Path $PSScriptRoot 'chat\grants.sql') -Raw |
    kubectl exec -i -n chatbot $primary -c postgres -- psql -U postgres -d chatbot -q --single-transaction -v ON_ERROR_STOP=1 -f - | Out-Null
Assert-Ok 'Granting each login its rights'

$manifest = (Get-Content (Join-Path $PSScriptRoot 'chat\chat-service.yaml') -Raw).Replace('{{IMAGE}}', $image)
$manifest | kubectl apply -f -
Assert-Ok 'Applying the chat service'

kubectl rollout status deployment/chat -n chatbot --timeout=300s
Assert-Ok 'Waiting for the three copies to be ready'
kubectl wait --for=condition=Ready certificate/chat-tls -n chatbot --timeout=120s
Assert-Ok 'Waiting for the HTTPS certificate'
kubectl get pods -n chatbot -l app=chat -o wide
Write-Host "`nThe chatbot is at https://chat.eam.test (entry point 10.50.0.200)."
