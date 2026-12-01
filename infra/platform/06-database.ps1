<#
Installs the chatbot's database: PostgreSQL in three copies with automatic takeover.

In order:
  1. The operator (CloudNativePG), the program that creates and looks after database copies,
     itself in two copies on different nodes (database\operator-values.yaml says why).
  2. Encrypted storage for the database's volumes, with a key generated here.
  3. Network rules: nothing may connect to the database except the parts that need to.
  4. The database cluster itself, described in database\cluster.yaml.

The operator generates the owner's password and keeps it in a cluster secret (chatbot-db-app). This
script generates one for each of the three narrow logins that running programs use (chat_web,
ticket_staff, backup_reader); what each may do is granted later, by 07-chat-service.ps1, once the
tables exist.
The storage key is kept in a cluster secret too, with a copy outside the project folder: without that
key the stored data cannot be read, so the copy is what makes a restore possible. Safe to run again.
#>

param(
    [string] $ChartVersion = '0.29.2',
    [string] $Kubeconfig   = "$HOME\.kube\eam-cluster.yaml",
    [string] $StorageKeyFile = "$HOME\.eam\longhorn-crypto-key"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
$database = Join-Path $PSScriptRoot 'database'

helm repo add cnpg https://cloudnative-pg.github.io/charts --force-update | Out-Null
Assert-Ok 'Adding the CloudNativePG chart repository'
helm upgrade --install cnpg cnpg/cloudnative-pg --namespace cnpg-system --create-namespace `
    --version $ChartVersion --values (Join-Path $database 'operator-values.yaml') --wait --timeout 5m
Assert-Ok 'CloudNativePG operator install'

# The key that encrypts the database's volumes. Created once; a later run reuses the saved one.
if (-not (Test-Path $StorageKeyFile)) {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    New-Item -ItemType Directory -Force (Split-Path $StorageKeyFile) | Out-Null
    [IO.File]::WriteAllText($StorageKeyFile, [Convert]::ToBase64String($bytes))
    Write-Host "Created a storage encryption key at $StorageKeyFile"
}
kubectl create secret generic longhorn-crypto --namespace longhorn-system `
    --from-file=CRYPTO_KEY_VALUE=$StorageKeyFile `
    --from-literal=CRYPTO_KEY_PROVIDER=secret --from-literal=CRYPTO_KEY_CIPHER=aes-xts-plain64 `
    --from-literal=CRYPTO_KEY_HASH=sha256 --from-literal=CRYPTO_KEY_SIZE=256 --from-literal=CRYPTO_PBKDF=argon2i `
    --dry-run=client -o yaml | kubectl apply --server-side --force-conflicts -f -    # server-side: keeps no second copy of the key in a note on the object
Assert-Ok 'Creating the storage encryption secret'
kubectl annotate secret longhorn-crypto -n longhorn-system kubectl.kubernetes.io/last-applied-configuration- | Out-Null
Assert-Ok 'Removing any second copy of the storage key left on the secret'
kubectl apply -f (Join-Path $database 'encrypted-storage.yaml')
Assert-Ok 'Creating the encrypted storage class'

kubectl create namespace chatbot --dry-run=client -o yaml | kubectl apply -f -
Assert-Ok 'Creating the chatbot namespace'
# Kubernetes itself now refuses any pod in this namespace that asks for more than an ordinary program
# needs (running as root, extra privileges, the node's own files). The database and chat service
# already keep to that; this stops a later change from quietly not doing so.
kubectl label namespace chatbot pod-security.kubernetes.io/enforce=restricted --overwrite
Assert-Ok 'Setting the pod rules for the chatbot namespace'
kubectl apply -f (Join-Path $database 'network-policy.yaml')
Assert-Ok 'Applying the network rules'

# A password for each narrow login in database\cluster.yaml, generated here once and kept only in the
# cluster. Sent to kubectl on standard input and applied server-side, so it appears in no command line,
# no output and no readable note on the secret. An existing secret is left alone: replacing it would
# change a password under a running service.
function Set-LoginSecret([string] $Name, [string] $User, [string] $HostName) {
    $existing = kubectl get secret $Name -n chatbot --ignore-not-found -o name
    # An empty answer must mean "not there", never "could not ask": a new password written over a
    # live one would lock the running service out.
    Assert-Ok "Checking for the login secret $Name"
    if ($existing) { return }
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $password = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    @{
        apiVersion = 'v1'; kind = 'Secret'; type = 'kubernetes.io/basic-auth'
        metadata   = @{ name = $Name; namespace = 'chatbot'; labels = @{ 'cnpg.io/reload' = 'true' } }
        stringData = @{ username = $User; password = $password; uri = "postgresql://${User}:$password@${HostName}:5432/chatbot" }
    } | ConvertTo-Json -Depth 4 | kubectl apply --server-side -f - | Out-Null
    Assert-Ok "Creating the login secret $Name"
}
Set-LoginSecret 'chatbot-db-chat-web'      'chat_web'      'chatbot-db-rw.chatbot'
Set-LoginSecret 'chatbot-db-ticket-staff'  'ticket_staff'  'chatbot-db-rw.chatbot'
Set-LoginSecret 'chatbot-db-backup-reader' 'backup_reader' 'chatbot-db-ro.chatbot'

kubectl apply -f (Join-Path $database 'cluster.yaml')
Assert-Ok 'Applying the database definition'

# The copies are created one after another: the primary first, then each follower copies from it.
kubectl wait --for=condition=Ready cluster/chatbot-db -n chatbot --timeout=600s
Assert-Ok 'Waiting for the database to be ready'

kubectl get cluster chatbot-db -n chatbot
kubectl get pods -n chatbot -l cnpg.io/cluster=chatbot-db -o wide
