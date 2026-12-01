<#
Sets up the backup that leaves the PC: a nightly dump of the chatbot's database, uploaded by Longhorn to
an Amazon S3 bucket.

In order:
  1. The bucket's access key goes into the cluster as a secret, read from a file outside the project.
  2. Longhorn is told where the bucket is and may back up a volume that nothing is using at the time.
  3. The nightly dump job and its volume (backup\database-dump.yaml).
  4. The nightly upload (backup\nightly-backup.yaml).
  5. An alert for a dump that has not succeeded for over a day (backup\backup-alerts.yaml).

The bucket and its restricted login are made by hand in the AWS console, once: see infra\README.md.
The key file is the one AWS offers for download ("Access key ID,Secret access key" and one line of values).
The key is never printed by this script. Safe to run again.

Restoring is not this script's job. A restore needs four things: the bucket, its key, the storage
encryption key (~\.eam\longhorn-crypto-key) and a cluster with Longhorn, which these build scripts
make. tests\Test-BackupRestore.ps1 shows a restore inside the cluster the backup came from;
09-restore-database.ps1 loads it onto a cluster built from nothing.

    .\08-backup.ps1 -Bucket eam-backup-7k3q9x -Region eu-north-1
#>

param(
    [Parameter(Mandatory)] [string] $Bucket,
    [Parameter(Mandatory)] [string] $Region,
    [string] $KeyFile    = "$HOME\.eam\aws-backup-key.csv",
    [string] $Kubeconfig = "$HOME\.kube\eam-cluster.yaml"
)

$ErrorActionPreference = 'Stop'
$env:KUBECONFIG = $Kubeconfig
. (Join-Path $PSScriptRoot '..\lib\Assert-Ok.ps1')
$backup = Join-Path $PSScriptRoot 'backup'

if (-not (Test-Path $KeyFile)) { throw "No key file at $KeyFile. Download it from the AWS console when creating the access key." }
$key = @(Import-Csv $KeyFile)
if ($key.Count -ne 1 -or -not $key[0].'Access key ID' -or -not $key[0].'Secret access key') {
    throw "$KeyFile is not an AWS access key file: expected the columns 'Access key ID' and 'Secret access key' and one line of values."
}

# Passed to kubectl on standard input, so the key appears in no command line and no output.
# --server-side matters: an ordinary "kubectl apply" keeps a readable copy of everything it was given
# in a note on the object itself, which for a secret means the key in plain text beside the encoded one.
$secret = @{
    apiVersion = 'v1'; kind = 'Secret'; type = 'Opaque'
    metadata   = @{ name = 'offsite-backup-key'; namespace = 'longhorn-system' }
    stringData = @{ AWS_ACCESS_KEY_ID = $key[0].'Access key ID'; AWS_SECRET_ACCESS_KEY = $key[0].'Secret access key' }
} | ConvertTo-Json
$secret | kubectl apply --server-side --force-conflicts -f - | Out-Null
Assert-Ok 'Storing the bucket key in the cluster'
# A secret first made by an ordinary apply (as this one was on 2026-11-29) still carries that copy.
kubectl annotate secret offsite-backup-key -n longhorn-system kubectl.kubernetes.io/last-applied-configuration- | Out-Null
Assert-Ok 'Removing any readable copy of the key left on the secret'

# Patches go through a file because Windows PowerShell strips the quotes from JSON given as an argument.
# The file holds no secret and is removed afterwards.
$patch = Join-Path $env:TEMP "eam-backup-patch-$PID.json"
try {
    @{ spec = @{ backupTargetURL = "s3://$Bucket@$Region/"; credentialSecret = 'offsite-backup-key' } } | ConvertTo-Json -Compress |
        Set-Content -Encoding ascii $patch
    kubectl patch backuptarget default -n longhorn-system --type merge --patch-file $patch | Out-Null
    Assert-Ok 'Telling Longhorn where the bucket is'

    # The dump's volume is attached only for the minute the dump runs. Without this, Longhorn skips it.
    '{"value":"true"}' | Set-Content -Encoding ascii $patch
    kubectl patch settings.longhorn.io allow-recurring-job-while-volume-detached -n longhorn-system --type merge --patch-file $patch | Out-Null
    Assert-Ok 'Allowing backups of a volume that is not in use'
}
finally { Remove-Item $patch -ErrorAction SilentlyContinue }

# Longhorn checks the bucket by listing it with the key. This is the proof the key and the bucket match.
$available = $false
foreach ($attempt in 1..24) {
    $available = (kubectl get backuptarget default -n longhorn-system -o jsonpath='{.status.available}') -eq 'true'
    if ($available) { break }
    Start-Sleep -Seconds 5
}
if (-not $available) {
    $why = kubectl get backuptarget default -n longhorn-system -o jsonpath='{.status.conditions[*].message}'
    throw "Longhorn cannot use the bucket s3://$Bucket in $Region after two minutes. It says: $why"
}

kubectl apply -f (Join-Path $backup 'database-dump.yaml')
Assert-Ok 'Creating the nightly database dump'
kubectl apply -f (Join-Path $backup 'nightly-backup.yaml')
Assert-Ok 'Creating the nightly upload'
kubectl apply -f (Join-Path $backup 'backup-alerts.yaml')
Assert-Ok 'Creating the alert for a dump that has stopped succeeding'

kubectl get backuptarget default -n longhorn-system
kubectl get cronjob database-dump -n chatbot
kubectl get recurringjob offsite-nightly -n longhorn-system
