#Requires -RunAsAdministrator
<#
Sets up the private network the cluster lives on. Run once, in an administrator PowerShell.

It does three things:
  1. Lets your Windows account manage Hyper-V without an administrator prompt each time.
  2. Creates a virtual switch that only this PC and the virtual machines are plugged into.
  3. Gives that network a route to the internet through this PC (NAT), so the VMs can download software.

Safe to run again: each step is skipped if it is already done.
Everything it prints is also saved under notes\evidence\assets, so a failed run can be diagnosed afterwards.
#>

$ErrorActionPreference = 'Stop'

$SwitchName = 'eam-cluster'
$NatName    = 'eam-cluster-nat'
$HostIp     = '10.50.0.1'      # this PC's address on the cluster network; the VMs use it as their gateway
$Subnet     = '10.50.0.0/24'
$PrefixLen  = 24

$logDir = Join-Path $PSScriptRoot '..\..\notes\evidence\assets'
New-Item -ItemType Directory -Force $logDir | Out-Null
Start-Transcript -Path (Join-Path $logDir ("network-setup-{0:yyyy-MM-dd-HHmm}.txt" -f (Get-Date))) | Out-Null

# What Hyper-V and Windows currently know about virtual networking. Printed when something goes wrong.
function Show-NetworkState {
    Write-Host "`n--- Hyper-V switches"
    Get-VMSwitch | Format-Table Name, SwitchType, Id -AutoSize | Out-String | Write-Host
    Write-Host '--- Hyper-V network adapters on this PC (including hidden)'
    Get-NetAdapter -IncludeHidden | Where-Object InterfaceDescription -like 'Hyper-V*' |
        Format-Table Name, InterfaceDescription, Status -AutoSize | Out-String | Write-Host
    Write-Host '--- Hyper-V virtual adapter devices Windows remembers'
    Get-PnpDevice | Where-Object InstanceId -like 'ROOT\VMS_*' |
        Format-Table Status, Present, FriendlyName, InstanceId -AutoSize | Out-String | Write-Host
    Write-Host '--- Recent Hyper-V networking events'
    Get-WinEvent -LogName 'Microsoft-Windows-Hyper-V-VmSwitch-Operational' -MaxEvents 15 -ErrorAction SilentlyContinue |
        Format-List TimeCreated, Id, LevelDisplayName, Message | Out-String | Write-Host
}

try {
    # 1. Hyper-V Administrators can create and run VMs but have no other admin rights.
    $me = "$env:COMPUTERNAME\$env:USERNAME"
    $members = Get-LocalGroupMember -Group 'Hyper-V Administrators' | Select-Object -ExpandProperty Name
    if ($members -contains $me) {
        Write-Host "Already in Hyper-V Administrators: $me"
    } else {
        Add-LocalGroupMember -Group 'Hyper-V Administrators' -Member $me
        Write-Host "Added $me to Hyper-V Administrators. Sign out and back in for it to take effect."
    }

    # 2. An internal switch connects the VMs to each other and to this PC, and to nothing else.
    $adapterName = "vEthernet ($SwitchName)"
    $switch = Get-VMSwitch -Name $SwitchName -ErrorAction SilentlyContinue
    if ($switch -and -not (Get-NetAdapter -Name $adapterName -ErrorAction SilentlyContinue)) {
        # A switch without its adapter on this PC is a leftover from a failed attempt. Start clean.
        Write-Host "Removing half-created switch: $SwitchName"
        Remove-VMSwitch -Name $SwitchName -Force
        $switch = $null
    }
    if ($switch) {
        Write-Host "Switch already exists: $SwitchName"
    } else {
        New-VMSwitch -Name $SwitchName -SwitchType Internal | Out-Null
        Write-Host "Created switch: $SwitchName"
    }

    # Windows adds a network adapter on this PC for the switch. Give it a fixed address.
    $adapter = Get-NetAdapter -Name $adapterName
    $current = Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
    if ($current.IPAddress -contains $HostIp) {
        Write-Host "Host address already set: $HostIp"
    } else {
        New-NetIPAddress -InterfaceIndex $adapter.ifIndex -IPAddress $HostIp -PrefixLength $PrefixLen | Out-Null
        Write-Host "Set host address: $HostIp/$PrefixLen"
    }

    # 3. NAT lets the VMs reach the internet using this PC's connection, without being reachable from outside.
    if (Get-NetNat -Name $NatName -ErrorAction SilentlyContinue) {
        Write-Host "NAT already exists: $NatName"
    } else {
        New-NetNat -Name $NatName -InternalIPInterfaceAddressPrefix $Subnet | Out-Null
        Write-Host "Created NAT for $Subnet"
    }

    Write-Host "`nNetwork ready:"
    Get-VMSwitch -Name $SwitchName | Format-Table Name, SwitchType -AutoSize | Out-String | Write-Host
    Get-NetNat -Name $NatName | Format-Table Name, InternalIPInterfaceAddressPrefix, Active -AutoSize | Out-String | Write-Host
}
catch {
    Write-Host "`nFAILED: $($_.Exception.Message)" -ForegroundColor Red
    Show-NetworkState
    exit 1
}
finally {
    Stop-Transcript | Out-Null
}
