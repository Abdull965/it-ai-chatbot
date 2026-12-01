<#
Creates one Ubuntu virtual machine directly on Hyper-V, with a fixed address, ready to log in to over SSH.
Now used only for the storage machine, by proxmox\00-create-storage.ps1. Until 2026-11-25 the Kubernetes
nodes were made this way; they are now virtual machines inside Proxmox.

Example (what 00-create-storage.ps1 runs):
    .\02-create-node.ps1 -Name storage-1 -Ip 10.50.0.30 -Cpus 2 -MemoryBytes 2GB -DiskBytes 30GB

Needs membership of Hyper-V Administrators (01-network.ps1 arranges that), not full administrator rights.
The machine configures itself on first boot from the files in cloud-init\, so there is no installer to click through.
If anything fails part way, whatever was created is removed again, so the same command can be re-run.
#>

param(
    [Parameter(Mandatory)] [ValidatePattern('^[a-z0-9-]+$')] [string] $Name,
    [Parameter(Mandatory)] [ValidatePattern('^10\.50\.0\.\d{1,3}$')] [string] $Ip,
    [int]    $Cpus       = 4,
    [long]   $MemoryBytes = 8GB,
    [long]   $DiskBytes   = 60GB,
    [string] $VmRoot      = 'E:\eam-vms',
    [string] $BaseDisk    = 'E:\eam-vms\images\ubuntu-noble\noble-base.vhdx',
    [string] $SshKeyPath  = "$HOME\.ssh\eam_cluster.pub"
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lib\New-SeedIso.ps1')

$SwitchName = 'eam-cluster'
$vmFolder   = Join-Path $VmRoot $Name
$disk       = Join-Path $vmFolder 'disk.vhdx'
$seedFolder = Join-Path $vmFolder 'seed'
$seedIso    = Join-Path $vmFolder 'seed.iso'

# Stop early with a clear reason, before anything is created.
if (Get-VM -Name $Name -ErrorAction SilentlyContinue) { throw "A VM named '$Name' already exists." }
if (Test-Path $vmFolder)          { throw "Folder $vmFolder already exists. Remove it if it is left over from an earlier attempt." }
if (-not (Test-Path $BaseDisk))   { throw "Base disk not found: $BaseDisk. Run 00-prepare.ps1 first." }
if (-not (Test-Path $SshKeyPath)) { throw "SSH public key not found: $SshKeyPath. Run 00-prepare.ps1 first." }
if (-not (Get-VMSwitch -Name $SwitchName -ErrorAction SilentlyContinue)) { throw "Switch '$SwitchName' is missing. Run 01-network.ps1 first." }
if (Test-Connection -ComputerName $Ip -Count 1 -Quiet) { throw "Address $Ip is already in use." }

# Packs this node's name, address and our SSH key into the seed disc that Ubuntu reads on first boot.
function New-NodeSeed {
    $values = @{
        '{{HOSTNAME}}'       = $Name
        '{{IP}}'             = $Ip
        '{{SSH_PUBLIC_KEY}}' = (Get-Content $SshKeyPath -Raw).Trim()
    }
    New-Item -ItemType Directory -Force $seedFolder | Out-Null
    foreach ($file in 'user-data', 'meta-data', 'network-config') {
        $text = Get-Content (Join-Path $PSScriptRoot "cloud-init\$file.yaml") -Raw
        foreach ($key in $values.Keys) { $text = $text.Replace($key, $values[$key]) }
        # Linux line endings and no byte-order mark, or cloud-init will not recognise the files.
        $text = $text -replace "`r`n", "`n"
        [IO.File]::WriteAllText((Join-Path $seedFolder $file), $text, (New-Object Text.UTF8Encoding($false)))
    }
    New-SeedIso -SourceFolder $seedFolder -IsoPath $seedIso
}

function New-NodeVm {
    # Each node gets its own copy of the base disk, grown to full size. Ubuntu expands into the space on first boot.
    Copy-Item $BaseDisk $disk
    fsutil sparse setflag $disk 0 | Out-Null    # Hyper-V refuses disks marked sparse, which the converter can leave behind
    Resize-VHD -Path $disk -SizeBytes $DiskBytes

    # Generation 2 is the modern VM type (UEFI, Secure Boot). Memory is fixed, as it was when this made Kubernetes nodes, which expect it not to change.
    New-VM -Name $Name -Generation 2 -MemoryStartupBytes $MemoryBytes -VHDPath $disk -SwitchName $SwitchName -Path $VmRoot | Out-Null
    Set-VM -Name $Name -ProcessorCount $Cpus -StaticMemory -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -CheckpointType Disabled
    Set-VMFirmware -VMName $Name -SecureBootTemplate MicrosoftUEFICertificateAuthority    # the template Linux needs
    Add-VMDvdDrive -VMName $Name -Path $seedIso
    Set-VMFirmware -VMName $Name -FirstBootDevice (Get-VMHardDiskDrive -VMName $Name)
}

function Wait-ForSsh {
    $deadline = (Get-Date).AddMinutes(5)
    while ((Get-Date) -lt $deadline) {
        if (Test-NetConnection -ComputerName $Ip -Port 22 -InformationLevel Quiet -WarningAction SilentlyContinue) { return }
        Start-Sleep -Seconds 5
    }
    throw "$Name did not answer on $Ip port 22 within 5 minutes."
}

# SSH answers well before first-boot setup is finished: packages are still being installed.
# The node is only ready for the next step once that setup reports it is done.
function Wait-ForFirstBootSetup {
    $ErrorActionPreference = 'Continue'     # refused connections are expected while the node is still setting up
    $privateKey = $SshKeyPath -replace '\.pub$'
    $deadline = (Get-Date).AddMinutes(10)
    while ((Get-Date) -lt $deadline) {
        # The admin account is itself created by first-boot setup, so the first few attempts are refused.
        $status = ssh -i $privateKey -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 `
            -o LogLevel=ERROR "eam@$Ip" 'cloud-init status --wait' 2>$null
        # Exit code 2 means "finished, with warnings" (a package that could not be upgraded, say). That is still done.
        if ($LASTEXITCODE -in 0, 2 -and "$status" -match 'status: done') { return }
        if ("$status" -match 'status: error') { throw "First-boot setup on $Name reported an error. Check: cloud-init status --long" }
        Start-Sleep -Seconds 5
    }
    throw "First-boot setup on $Name did not finish within 10 minutes."
}

try {
    New-NodeSeed
    New-NodeVm
    Start-VM -Name $Name
    Write-Host "Started $Name. Waiting for it to finish first boot and answer on $Ip ..."
    Wait-ForSsh
    Wait-ForFirstBootSetup
    Write-Host "$Name is up. Log in with:  ssh -i $($SshKeyPath -replace '\.pub$') eam@$Ip"
}
catch {
    Write-Host "Creating $Name failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Removing what was created for $Name ..."
    if (Get-VM -Name $Name -ErrorAction SilentlyContinue) {
        Stop-VM -Name $Name -TurnOff -Force -ErrorAction SilentlyContinue
        Remove-VM -Name $Name -Force
    }
    Remove-Item $vmFolder -Recurse -Force -ErrorAction SilentlyContinue
    throw
}
