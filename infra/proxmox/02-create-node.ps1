<#
Creates one Proxmox node: a Hyper-V virtual machine that installs Proxmox VE by itself and can run
virtual machines of its own.

Example:
    .\02-create-node.ps1 -Name pve-1 -Ip 10.50.0.21 -Mac 00155D500021 -InstallerIso E:\eam-vms\iso\pve-1-auto.iso

The installer disc must already hold this node's answers (name, address, network card), so there is no
installer to click through. 01-prepare-discs.ps1 makes the discs from the same plan (nodes.ps1), so the
address and network card given here must be the ones in that plan.
Needs membership of Hyper-V Administrators, not full administrator rights.
If anything fails part way, whatever was created is removed again, so the same command can be re-run.
#>

param(
    [Parameter(Mandatory)] [ValidatePattern('^[a-z0-9-]+$')] [string] $Name,
    [Parameter(Mandatory)] [ValidatePattern('^10\.50\.0\.\d{1,3}$')] [string] $Ip,
    [Parameter(Mandatory)] [ValidatePattern('^00155D[0-9A-F]{6}$')] [string] $Mac,
    [Parameter(Mandatory)] [string] $InstallerIso,
    [int]    $Cpus        = 6,
    # Room for Proxmox itself (about 1 GB) and two 5 GB Kubernetes nodes: its own, and one taken over
    # from a node that has failed or is being emptied.
    [long]   $MemoryBytes = 11GB,
    [long]   $DiskBytes   = 64GB,
    [string] $VmRoot      = 'E:\eam-vms'
)

$ErrorActionPreference = 'Stop'

$SwitchName = 'eam-cluster'
$vmFolder   = Join-Path $VmRoot $Name
$disk       = Join-Path $vmFolder 'disk.vhdx'

# Stop early with a clear reason, before anything is created.
if (Get-VM -Name $Name -ErrorAction SilentlyContinue) { throw "A VM named '$Name' already exists." }
if (Test-Path $vmFolder)             { throw "Folder $vmFolder already exists. Remove it if it is left over from an earlier attempt." }
if (-not (Test-Path $InstallerIso))  { throw "Installer disc not found: $InstallerIso." }
if (-not (Get-VMSwitch -Name $SwitchName -ErrorAction SilentlyContinue)) { throw "Switch '$SwitchName' is missing. Run hyperv\01-network.ps1 first." }
if (Test-Connection -ComputerName $Ip -Count 1 -Quiet) { throw "Address $Ip is already in use." }

function New-ProxmoxVm {
    New-Item -ItemType Directory -Force $vmFolder | Out-Null
    New-VHD -Path $disk -SizeBytes $DiskBytes -Dynamic | Out-Null

    # Generation 1 (the older VM type) on purpose. As a generation 2 VM the Proxmox 9.2 installer
    # started but could not find its own disc (notes/evidence/2026-11-25.md).
    New-VM -Name $Name -Generation 1 -MemoryStartupBytes $MemoryBytes -VHDPath $disk -SwitchName $SwitchName -Path $VmRoot | Out-Null
    # Memory must be fixed: Hyper-V will not pass virtualisation through to a VM whose memory can change.
    Set-VM -Name $Name -ProcessorCount $Cpus -StaticMemory -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -CheckpointType Disabled

    # This is what lets Proxmox run its own virtual machines at full speed instead of emulating a processor.
    Set-VMProcessor -VMName $Name -ExposeVirtualizationExtensions $true

    # The installer finds its network card by this address, so it is fixed. Spoofing is allowed because
    # the machines inside Proxmox send traffic through this card under their own addresses.
    Set-VMNetworkAdapter -VMName $Name -StaticMacAddress $Mac -MacAddressSpoofing On

    # Disk first: it is empty on the first start, so the VM falls through to the installer disc. After
    # the install it starts from the disk, and the installer does not run a second time.
    Set-VMDvdDrive -VMName $Name -Path $InstallerIso
    Set-VMBios -VMName $Name -StartupOrder IDE, CD, LegacyNetworkAdapter, Floppy
}

# The web interface only answers once Proxmox is installed and has restarted from its own disk.
function Wait-ForProxmox {
    $deadline = (Get-Date).AddMinutes(20)
    while ((Get-Date) -lt $deadline) {
        if (Test-NetConnection -ComputerName $Ip -Port 8006 -InformationLevel Quiet -WarningAction SilentlyContinue) { return }
        Start-Sleep -Seconds 10
    }
    throw "$Name did not answer on $Ip port 8006 within 20 minutes. Open its console in Hyper-V Manager to see where the installer stopped."
}

try {
    # A machine built earlier at this address had another identity; forget it, or SSH will refuse the new one.
    & { $ErrorActionPreference = 'Continue'; ssh-keygen -R $Ip 2>$null | Out-Null }
    New-ProxmoxVm
    Start-VM -Name $Name
    $started = Get-Date
    Write-Host "Started $Name. Proxmox is installing itself; waiting for it to answer on $Ip ..."
    Wait-ForProxmox
    # Take the installer disc out. Left in, a node whose disk ever failed to start would fall through to
    # the disc and reinstall itself, wiping the node without being asked.
    Set-VMDvdDrive -VMName $Name -Path $null
    Write-Host ("{0} is up after {1:N0} s. Web interface: https://{2}:8006" -f $Name, ((Get-Date) - $started).TotalSeconds, $Ip)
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
