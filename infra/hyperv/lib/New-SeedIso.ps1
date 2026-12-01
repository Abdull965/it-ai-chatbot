<#
Builds the small disc image that Ubuntu's first-boot tool (cloud-init) reads its settings from.

cloud-init looks for a disc labelled CIDATA holding files named user-data, meta-data and network-config.
Windows can create disc images through a built-in component (IMAPI), so no extra software is needed.
#>

# IMAPI hands back the image as a COM stream. PowerShell cannot read that directly, so this helper copies it to a file.
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

public static class SeedIsoWriter
{
    public static void Save(object comStream, string path, int blockSize, int totalBlocks)
    {
        var stream = (IStream)comStream;
        var buffer = new byte[blockSize];
        var bytesRead = Marshal.AllocHGlobal(sizeof(int));
        try
        {
            using (var file = File.Create(path))
            {
                for (var i = 0; i < totalBlocks; i++)
                {
                    stream.Read(buffer, blockSize, bytesRead);
                    file.Write(buffer, 0, Marshal.ReadInt32(bytesRead));
                }
            }
        }
        finally
        {
            Marshal.FreeHGlobal(bytesRead);
        }
    }
}
'@

function New-SeedIso {
    param(
        [Parameter(Mandatory)] [string] $SourceFolder,   # folder holding user-data, meta-data, network-config
        [Parameter(Mandatory)] [string] $IsoPath
    )

    foreach ($required in 'user-data', 'meta-data', 'network-config') {
        if (-not (Test-Path (Join-Path $SourceFolder $required))) {
            throw "Seed folder is missing '$required': $SourceFolder"
        }
    }

    $image = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
    $image.FileSystemsToCreate = 3      # ISO9660 plus Joliet; Joliet keeps the hyphenated file names intact
    $image.VolumeName = 'CIDATA'
    $image.Root.AddTree($SourceFolder, $false)

    $result = $image.CreateResultImage()
    [SeedIsoWriter]::Save($result.ImageStream, $IsoPath, $result.BlockSize, $result.TotalBlocks)
}
