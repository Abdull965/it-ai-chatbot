<#
Saves a picture of a Hyper-V virtual machine's screen as a PNG, without opening its console window.
Used to see where an unattended install has got to, and to keep that as evidence.

Example:
    .\Save-VmScreen.ps1 -Name pve-trial -Path ..\..\notes\evidence\assets\pve-trial-install.png
#>

param(
    [Parameter(Mandatory)] [string] $Name,
    [Parameter(Mandatory)] [string] $Path,
    [int] $Width  = 1024,
    [int] $Height = 768
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$namespace = 'root\virtualization\v2'
$vm = Get-CimInstance -Namespace $namespace -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
if (-not $vm) { throw "No VM named '$Name'." }
$settings = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_VirtualSystemSettingData |
    Where-Object VirtualSystemType -eq 'Microsoft:Hyper-V:System:Realized'
$service = Get-CimInstance -Namespace $namespace -ClassName Msvm_VirtualSystemManagementService

$result = Invoke-CimMethod -InputObject $service -MethodName GetVirtualSystemThumbnailImage -Arguments @{
    TargetSystem = $settings; WidthPixels = [uint16]$Width; HeightPixels = [uint16]$Height
}
if ($result.ReturnValue -ne 0 -or -not $result.ImageData) { throw "Hyper-V returned no picture for '$Name' (code $($result.ReturnValue)). Is it running?" }

# Hyper-V hands back raw pixels, 16 bits each, with no file header.
# Through this interface the pixels arrive behind four bytes that are not part of the picture.
$pixels = $Width * $Height * 2
$data   = [byte[]]$result.ImageData
if ($data.Length -ne $pixels + 4) { throw "Unexpected picture data from Hyper-V: $($data.Length) bytes for $pixels bytes of pixels." }
$bitmap = New-Object Drawing.Bitmap($Width, $Height, [Drawing.Imaging.PixelFormat]::Format16bppRgb565)
$area   = New-Object Drawing.Rectangle(0, 0, $Width, $Height)
$bits   = $bitmap.LockBits($area, [Drawing.Imaging.ImageLockMode]::WriteOnly, $bitmap.PixelFormat)
[Runtime.InteropServices.Marshal]::Copy($data, 4, $bits.Scan0, $pixels)
$bitmap.UnlockBits($bits)
$bitmap.Save($Path, [Drawing.Imaging.ImageFormat]::Png)
$bitmap.Dispose()
Write-Host "Saved $Path"
