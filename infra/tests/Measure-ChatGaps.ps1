<#
Reads a CSV written by Watch-ChatHealth.ps1 and, for each path, counts failed requests (anything but 200)
between two times and finds the longest stretch of failures: from the first failed request to the next
request that succeeded.
#>

param(
    [Parameter(Mandatory)] [string] $CsvPath,
    [Parameter(Mandatory)] [datetime] $From,
    [Parameter(Mandatory)] [datetime] $To
)

$rows = Import-Csv $CsvPath | ForEach-Object { $_ | Add-Member -PassThru NoteProperty When ([datetime]$_.time) } |
    Where-Object { $_.When -ge $From -and $_.When -le $To }
foreach ($group in $rows | Group-Object path) {
    $failed = @($group.Group | Where-Object code -ne '200')
    $longest = 0.0; $start = $null
    foreach ($row in $group.Group) {
        if ($row.code -ne '200') { if (-not $start) { $start = $row.When } }
        elseif ($start) { $longest = [math]::Max($longest, ($row.When - $start).TotalSeconds); $start = $null }
    }
    if ($start) { $longest = [math]::Max($longest, ($group.Group[-1].When - $start).TotalSeconds) }
    [pscustomobject]@{
        Path = $group.Name; Requests = $group.Count; Failed = $failed.Count
        FailedCodes = ($failed | Group-Object code | ForEach-Object { "$($_.Name) x$($_.Count)" }) -join ', '
        LongestFailureSeconds = [math]::Round($longest, 1)
    }
}
