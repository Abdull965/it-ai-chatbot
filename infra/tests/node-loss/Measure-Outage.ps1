<#
Reads the CSV written by Watch-Availability.ps1 and reports, for each site, how many requests failed
and the longest outage: from the first failed request to the next one that succeeded.

A failed request takes up to two seconds to give up, so counting failed requests would understate the gap.
The outage is therefore measured on the clock, not by counting.
#>

param(
    [Parameter(Mandatory)] [string] $LogPath
)

# The log holds times of day only. A time earlier than the one before it means the run passed midnight.
function ConvertTo-RunTime([string] $Text, [datetime] $Previous) {
    $time = [datetime]::ParseExact($Text, 'HH:mm:ss', $null)
    $time = $Previous.Date + $time.TimeOfDay
    if ($time -lt $Previous) { $time = $time.AddDays(1) }
    $time
}

function Format-Outage([datetime] $From, [datetime] $To, [string] $Note) {
    '{0} s ({1:HH:mm:ss} to {2:HH:mm:ss}){3}' -f [int] ($To - $From).TotalSeconds, $From, $To, $Note
}

# A row cut short (the watcher was stopped mid-write, say) says nothing about the site, so it is left out.
# A complete row with a time that cannot be read is different: the file is not what we think it is, so stop.
$all  = @(Import-Csv $LogPath)
$rows = @($all | Where-Object { $_.time -and $_.target -and $_.ok -in 'True', 'False' })
if ($all.Count -ne $rows.Count) { Write-Warning "$($all.Count - $rows.Count) incomplete row(s) ignored." }
foreach ($row in $rows) {
    if ($row.time -notmatch '^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$') {
        throw "Unreadable time '$($row.time)' for $($row.target) in $LogPath. Expected HH:mm:ss."
    }
}
if (-not $rows) {
    # Say so in the results themselves; an empty table would look like "nothing went wrong".
    [pscustomobject]@{ Site = '(none)'; Requests = 0; Failed = 0; LongestOutage = 'no measurements in the file'; MedianMillis = $null }
    return
}

foreach ($group in $rows | Group-Object target) {
    $clock = [datetime]::MinValue.AddDays(1)
    $longest = [timespan]::Zero
    $worst = 'none'
    $outageStart = $null

    foreach ($row in $group.Group) {
        $clock = ConvertTo-RunTime $row.time $clock
        if ($row.ok -eq 'False') {
            if (-not $outageStart) { $outageStart = $clock }
            continue
        }
        if ($outageStart) {
            if (($clock - $outageStart) -gt $longest) {
                $longest = $clock - $outageStart
                $worst = Format-Outage $outageStart $clock ''
            }
            $outageStart = $null
        }
    }
    # The log can end while a site is still down. That outage counts too, measured up to the last request.
    if ($outageStart -and ($clock - $outageStart) -ge $longest) {
        $worst = Format-Outage $outageStart $clock ', still down when the log ended'
    }

    $good = @($group.Group | Where-Object ok -eq 'True' | ForEach-Object { [int] $_.millis } | Sort-Object)
    [pscustomobject]@{
        Site          = $group.Name
        Requests      = $group.Count
        Failed        = $group.Count - $good.Count
        LongestOutage = $worst
        MedianMillis  = if ($good) { $good[[math]::Floor(($good.Count - 1) / 2)] } else { $null }
    }
}
