<#
Shared by the test scripts in this folder: collects PASS/FAIL lines, prints them, saves them as evidence
and sets the exit code. Dot-source it: . (Join-Path $PSScriptRoot 'lib\Results.ps1')
#>

$script:results = New-Object System.Collections.Generic.List[object]

function Add-Result([string] $Check, [bool] $Passed, [string] $Detail) {
    $script:results.Add([pscustomobject]@{ Check = $Check; Result = $(if ($Passed) { 'PASS' } else { 'FAIL' }); Detail = $Detail })
}

# Prints the table, saves it under notes\evidence\assets with the test's name, and exits 1 if anything failed.
function Complete-Test([string] $Name) {
    $table = $script:results | Format-Table -AutoSize -Wrap | Out-String -Width 200
    Write-Host $table
    # $PSScriptRoot here is this lib folder, so the project root is three levels up.
    $dir = Join-Path $PSScriptRoot '..\..\..\notes\evidence\assets'
    $log = Join-Path $dir ("{0}-{1:yyyy-MM-dd-HHmmss}.txt" -f $Name, (Get-Date))
    $table | Out-File $log -Encoding utf8
    Write-Host "Saved to $log"
    if ($script:results.Count -eq 0 -or $script:results.Result -contains 'FAIL') { exit 1 }
    exit 0
}
