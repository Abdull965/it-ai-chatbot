<#
Deletes the whole platform: the three Proxmox nodes, the storage machine, and every disk they have.
Everything that ran on them goes with them: the Kubernetes cluster, the database, the tickets.

What is left: the downloaded Ubuntu image and Proxmox installer discs (so a rebuild downloads nothing),
the SSH key, and the secrets folder. Build-All.ps1 reuses those and builds the rest again.

It exists so that "rebuilt from nothing" can be tested honestly. It needs -Yes.

    .\99-remove-everything.ps1 -Yes
#>

param(
    [switch] $Yes,
    [string] $VmRoot = 'E:\eam-vms'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'nodes.ps1')

if (-not $Yes) { throw 'This deletes every virtual machine of the platform and all their disks. Run it again with -Yes if that is what you want.' }

$machines = @($ProxmoxNodes | ForEach-Object { @{ Name = $_.Name; Addresses = @($_.Ip, $_.Guest.Ip) } }) +
            @(@{ Name = $StorageVm.Name; Addresses = @($StorageVm.Ip) })

foreach ($machine in $machines) {
    # Listed and filtered, not asked for by name with errors silenced: without the right to manage Hyper-V
    # that would look like "no such machine", and the folder of a running machine would be deleted next.
    $vm = Get-VM | Where-Object Name -eq $machine.Name
    if ($vm) {
        # Power off, not shut down: nothing on these disks is being kept.
        if ($vm.State -ne 'Off') { Stop-VM -Name $machine.Name -TurnOff -Force }
        Remove-VM -Name $machine.Name -Force
    }
    $folder = Join-Path $VmRoot $machine.Name
    if (Test-Path $folder) { Remove-Item $folder -Recurse -Force }
    # The rebuilt machines will have new identities; SSH would refuse them while it remembers the old ones.
    foreach ($address in $machine.Addresses) {
        & { $ErrorActionPreference = 'Continue'; ssh-keygen -R $address 2>$null | Out-Null }
    }
    Write-Host "$($machine.Name) removed."
}

Get-VM | Format-Table Name, State -AutoSize
