<#
Checks Measure-Outage.ps1 against small CSV files whose right answers are known by hand: no failures, one
failure, several separate outages, an outage still going at the end, one target only, a run across midnight,
the median of an odd number of answers, an empty file and malformed rows.

Writes its CSV files to a temporary folder and removes it. Touches nothing in the cluster.
-MeasureScript lets a deliberately broken copy be checked, to show these checks can fail.
#>

param(
    [string] $MeasureScript = (Join-Path $PSScriptRoot 'Measure-Outage.ps1')
)

. (Join-Path $PSScriptRoot '..\lib\Results.ps1')
$work = Join-Path $env:TEMP "tester-measure-outage-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory $work | Out-Null
$header = 'time,target,ok,millis'

# Writes the rows to a CSV and returns Measure-Outage's result rows, or the error text if it threw.
function Invoke-Measure([string] $Name, [string[]] $Rows) {
    $path = Join-Path $work "$Name.csv"
    [IO.File]::WriteAllLines($path, $Rows)
    # The leading comma keeps a one-row result an array: Windows PowerShell 5.1 gives a lone object no .Count.
    try { , @(& $MeasureScript -LogPath $path) } catch { "ERROR: $($_.Exception.Message)" }
}

function Show([object[]] $Out) { ($Out | ForEach-Object { if ($_ -is [string]) { $_ } else { "$($_.Site): $($_.Requests) req, $($_.Failed) failed, '$($_.LongestOutage)', median $($_.MedianMillis)" } }) -join ' | ' }

try {
    $out = Invoke-Measure 'none' @($header, '10:00:00,site,True,10', '10:00:01,site,True,12', '10:00:02,site,True,14')
    Add-Result 'No failures: 0 failed, outage none' ($out.Count -eq 1 -and $out[0].Failed -eq 0 -and $out[0].LongestOutage -eq 'none') (Show $out)

    $out = Invoke-Measure 'one' @($header, '10:00:00,site,True,10', '10:00:01,site,False,2000', '10:00:03,site,True,10')
    Add-Result 'One failure: outage measured on the clock (2 s)' ($out[0].Failed -eq 1 -and $out[0].LongestOutage -eq '2 s (10:00:01 to 10:00:03)') (Show $out)

    $out = Invoke-Measure 'several' @($header, '10:00:00,site,True,10', '10:00:01,site,False,2000', '10:00:03,site,True,10',
        '10:00:04,site,False,2000', '10:00:06,site,False,2000', '10:00:09,site,True,10', '10:00:10,site,False,2000', '10:00:11,site,True,10')
    Add-Result 'Several outages: the longest is chosen (5 s)' ($out[0].Failed -eq 4 -and $out[0].LongestOutage -eq '5 s (10:00:04 to 10:00:09)') (Show $out)

    $out = Invoke-Measure 'still' @($header, '10:00:00,site,True,10', '10:00:01,site,False,2000', '10:00:02,site,False,2000')
    Add-Result 'Outage still going at the end is reported as such' ($out[0].Failed -eq 2 -and $out[0].LongestOutage -match '^1 s \(10:00:01 to 10:00:02\), still down when the log ended$') (Show $out)

    $out = Invoke-Measure 'two' @($header, '10:00:00,site,True,10', '10:00:00,grafana,False,2000', '10:00:01,site,True,10', '10:00:01,grafana,True,20')
    $site = $out | Where-Object Site -eq 'site'; $graf = $out | Where-Object Site -eq 'grafana'
    Add-Result 'Two targets are measured separately' ($out.Count -eq 2 -and $site.Failed -eq 0 -and $graf.Failed -eq 1 -and $graf.LongestOutage -eq '1 s (10:00:00 to 10:00:01)') (Show $out)

    $out = Invoke-Measure 'single' @($header, '10:00:00,grafana,True,10', '10:00:01,grafana,False,2000', '10:00:04,grafana,True,10')
    Add-Result 'Single target gives one row' ($out.Count -eq 1 -and $out[0].Site -eq 'grafana' -and $out[0].LongestOutage -eq '3 s (10:00:01 to 10:00:04)') (Show $out)

    $out = Invoke-Measure 'midnight' @($header, '23:59:57,site,True,10', '23:59:58,site,False,2000', '23:59:59,site,False,2000', '00:00:02,site,True,10')
    Add-Result 'Outage across midnight is 4 s' ($out[0].Failed -eq 2 -and $out[0].LongestOutage -match '^4 s') (Show $out)

    $out = Invoke-Measure 'median' @($header, '10:00:00,site,True,10', '10:00:01,site,True,20', '10:00:02,site,True,30')
    Add-Result 'Median of 10, 20, 30 ms is 20' ($out[0].MedianMillis -eq 20) (Show $out)

    # An empty or header-only file means the watcher wrote nothing; that must be said, not passed over in silence.
    foreach ($case in @(@{ Name = 'empty'; Rows = [string[]] @() }, @{ Name = 'header-only'; Rows = [string[]] @($header) })) {
        $out = Invoke-Measure $case.Name $case.Rows
        Add-Result "$($case.Name) file gives a clear message, not silence" (@($out).Count -gt 0) "output: '$(Show $out)'"
    }

    $out = Invoke-Measure 'badtime' @($header, '10:00:00,site,True,10', 'garbage,site,False,2000', '10:00:02,site,True,10')
    Add-Result 'Malformed time stops with an error' ("$out" -like 'ERROR:*') (Show $out)

    # A row cut short has no ok value. It must not be counted as a real failed request.
    $out = Invoke-Measure 'shortrow' @($header, '10:00:00,site,True,10', '10:00:01,site', '10:00:02,site,True,10')
    Add-Result 'Row with missing fields is rejected, not counted as a failure' ("$out" -like 'ERROR:*' -or ($out[0].Failed -eq 0)) (Show $out)
}
finally {
    Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
}

Complete-Test 'measure-outage-check'
