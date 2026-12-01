<#
Builds the whole platform from nothing, in order, and then tests it. Run with your normal account.

Before the first run on a PC: enable Hyper-V, and run hyperv\01-network.ps1 once as administrator.
Each step is timed, and the whole run is saved under notes\evidence\assets as proof of a repeatable build.
It stops at the first step that fails.
#>

param(
    [switch] $SkipTests,
    # Carry on from the named step after a failure has been fixed, for example -StartAt 'Monitoring'.
    [string] $StartAt,
    # The off-site backup needs a bucket made by hand in AWS and its key file (see README.md). Without
    # these two the platform is still built and tested; it just has no backup outside the PC.
    [string] $BackupBucket,
    [string] $BackupRegion,
    # Fill the new database from the newest backup in that bucket, instead of leaving it empty.
    # The order changes for this: the backup is set up and the database loaded before the chat service
    # is installed, because the chat service would otherwise create empty tables in the way.
    [switch] $RestoreDatabase,
    # Passed to 09-restore-database.ps1 as -Expect: what the restored database must hold.
    [hashtable] $RestoreExpect = @{},
    # Passed to 09-restore-database.ps1 as -BackupUrl: which backup to load. Needed once the bucket
    # holds backups from more than one cluster; the restore step lists them and stops if it is missing.
    [string] $RestoreBackupUrl
)

if ($RestoreDatabase -and -not ($BackupBucket -and $BackupRegion)) { throw '-RestoreDatabase needs -BackupBucket and -BackupRegion: the backup is in the bucket.' }
if ([bool]$BackupBucket -ne [bool]$BackupRegion) { throw '-BackupBucket and -BackupRegion go together: give both or neither.' }

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$log  = Join-Path $here ("..\notes\evidence\assets\build-all-{0:yyyy-MM-dd-HHmm}.txt" -f (Get-Date))
Start-Transcript -Path $log | Out-Null

$steps = [ordered]@{
    'Prepare image and SSH key'      = { & "$here\hyperv\00-prepare.ps1" }
    'Storage machine, shared disk'   = { & "$here\proxmox\00-create-storage.ps1" }
    'Proxmox installer discs'        = { & "$here\proxmox\01-prepare-discs.ps1" }
    'Create the Proxmox nodes'       = {
        . "$here\proxmox\nodes.ps1"
        foreach ($node in $ProxmoxNodes) {
            if (Get-VM -Name $node.Name -ErrorAction SilentlyContinue) { Write-Host "$($node.Name) already exists."; continue }
            & "$here\proxmox\02-create-node.ps1" -Name $node.Name -Ip $node.Ip -Mac $node.Mac -InstallerIso (Join-Path $IsoFolder "$($node.Name)-auto.iso")
        }
    }
    'Form the Proxmox cluster'       = { & "$here\proxmox\03-form-cluster.ps1" }
    'Kubernetes machines in Proxmox' = { & "$here\proxmox\04-create-guests.ps1" }
    'High availability for them'     = { & "$here\proxmox\05-high-availability.ps1" }
    'Form the Kubernetes cluster'    = { & "$here\k3s\01-install-cluster.ps1" -NewCluster }
    'Load balancer (MetalLB)'        = { & "$here\platform\01-metallb.ps1" }
    'Certificates (cert-manager)'    = { & "$here\platform\02-cert-manager.ps1" }
    'Replicated storage (Longhorn)'  = { & "$here\platform\03-longhorn.ps1" }
    'Monitoring'                     = { & "$here\platform\04-monitoring.ps1" }
    'Storage health into monitoring' = { & "$here\platform\03-longhorn.ps1" }
    'Entry point and DNS on 3 nodes' = { & "$here\platform\05-entry-point-and-dns.ps1" }
    'Database (PostgreSQL x3)'       = { & "$here\platform\06-database.ps1" }
}
$backup = { & "$here\platform\08-backup.ps1" -Bucket $BackupBucket -Region $BackupRegion }
$chat   = { & "$here\platform\07-chat-service.ps1" }
if ($RestoreDatabase) {
    $steps['Off-site backup']                  = $backup
    $steps['Database loaded from the backup']  = { & "$here\platform\09-restore-database.ps1" -Expect $RestoreExpect -BackupUrl $RestoreBackupUrl }
    $steps['Chat service (x3)']                = $chat
} else {
    $steps['Chat service (x3)'] = $chat
    if ($BackupBucket) { $steps['Off-site backup'] = $backup }
    else { Write-Host 'No -BackupBucket given: the off-site backup is not set up by this run.' }
}
if (-not $SkipTests) {
    foreach ($test in 'Test-Platform', 'Test-Certificates', 'Test-LoadBalancer', 'Test-StoragePersistence', 'Test-ClusterNetwork', 'Test-Monitoring', 'Test-PlatformHardening', 'Test-Database', 'Test-ChatService', 'Test-DatabaseLogins', 'Test-DatabaseLoginEscapes') {
        # Tests deliberately provoke errors (a request that must be refused, say), so they must not run under
        # this script's stop-on-first-error setting. They report failure through their exit code instead.
        $steps["Test: $test"] = [scriptblock]::Create(
            "`$ErrorActionPreference = 'Continue'; & '$here\tests\$test.ps1'; if (`$LASTEXITCODE -ne 0) { throw '$test reported failures.' }")
    }
}

if ($StartAt) {
    if (-not $steps.Contains($StartAt)) { throw "No step named '$StartAt'. Steps: $($steps.Keys -join '; ')" }
    foreach ($name in @($steps.Keys)) { if ($name -eq $StartAt) { break }; $steps.Remove($name) }
}

$timings = New-Object System.Collections.Generic.List[object]
$total = [Diagnostics.Stopwatch]::StartNew()
try {
    foreach ($name in $steps.Keys) {
        Write-Host "`n########## $name"
        $watch = [Diagnostics.Stopwatch]::StartNew()
        & $steps[$name]
        $timings.Add([pscustomobject]@{ Step = $name; Seconds = [int] $watch.Elapsed.TotalSeconds })
    }
    Write-Host "`nBuild finished in $([math]::Floor($total.Elapsed.TotalMinutes)) min $($total.Elapsed.Seconds) s."
}
finally {
    $timings | Format-Table -AutoSize | Out-String | Write-Host
    Stop-Transcript | Out-Null
    Write-Host "Log saved to $log"
}
