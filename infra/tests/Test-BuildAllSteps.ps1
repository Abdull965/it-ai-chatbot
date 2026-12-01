<#
Checks Build-All.ps1's plan without building anything: that -RestoreDatabase without a bucket stops
before anything runs, which steps it plans and in what order, and that -StartAt resumes at the right one.

The parameter check is run for real (the script throws before its first step). The step list is made by
the script's own statements, taken from Build-All.ps1 by parsing it and run here with the step blocks
only stored, never called.

    .\Test-BuildAllSteps.ps1
#>

param(
    [string] $BuildAll = (Join-Path $PSScriptRoot '..\Build-All.ps1')
)

. (Join-Path $PSScriptRoot 'lib\Results.ps1')
$BuildAll = (Resolve-Path $BuildAll).Path
$assets = Join-Path $PSScriptRoot '..\..\notes\evidence\assets'

# 1. The early refusal, run for real. A started build would leave a new build-all log; none must appear.
foreach ($case in @(@('-RestoreDatabase'), @('-RestoreDatabase', '-BackupBucket', 'some-bucket'), @('-RestoreDatabase', '-BackupRegion', 'eu-north-1'))) {
    $logsBefore = @(Get-ChildItem $assets -Filter 'build-all-*.txt').Count
    $errFile = Join-Path $env:TEMP "build-all-refusal-$PID.txt"
    $watch = [Diagnostics.Stopwatch]::StartNew()
    & { $ErrorActionPreference = 'Continue'; powershell -NoProfile -ExecutionPolicy Bypass -File $BuildAll @case 2> $errFile | Out-Null }
    $code = $LASTEXITCODE; $watch.Stop()
    $message = (Get-Content $errFile -Raw) -replace '\s+', ' '
    Remove-Item $errFile -ErrorAction SilentlyContinue
    $logsAfter = @(Get-ChildItem $assets -Filter 'build-all-*.txt').Count
    Add-Result "Build-All $($case -join ' ') stops before doing anything" ($code -ne 0 -and $message -match '-RestoreDatabase needs -BackupBucket and -BackupRegion' -and $logsAfter -eq $logsBefore) "exit $code in $($watch.ElapsedMilliseconds) ms; new build logs: $($logsAfter - $logsBefore)"
}

# 2. The plan, from the script's own statements: from "$steps = ..." to the -StartAt block, inclusive.
$ast = [System.Management.Automation.Language.Parser]::ParseFile($BuildAll, [ref] $null, [ref] $null)
$statements = $ast.EndBlock.Statements
$first = @($statements).IndexOf(($statements | Where-Object { $_.Extent.Text -match '^\$steps = \[ordered\]' } | Select-Object -First 1))
$last  = @($statements).IndexOf(($statements | Where-Object { $_.Extent.Text -match '^if \(\$StartAt\)' } | Select-Object -First 1))
Add-Result 'The step-building statements were found in Build-All.ps1' ($first -ge 0 -and $last -gt $first) "statements $first to $last"
$planText = ($statements[$first..$last] | ForEach-Object { $_.Extent.Text }) -join "`n"

function Get-Plan([hashtable] $With) {
    $here = 'C:\nowhere'; $SkipTests = $false; $StartAt = $null; $BackupBucket = $null; $BackupRegion = $null
    $RestoreDatabase = $false; $RestoreExpect = @{}; $RestoreBackupUrl = $null
    foreach ($k in $With.Keys) { Set-Variable -Name $k -Value $With[$k] }
    try { & { . ([scriptblock]::Create($planText)) 6>$null; @($steps.Keys) } } catch { "ERROR: $($_.Exception.Message)" }
}
function Get-Platform($plan) { @($plan | Where-Object { $_ -notmatch '^Test: ' }) }

$plan = Get-Plan @{ RestoreDatabase = $true; BackupBucket = 'b'; BackupRegion = 'r' }
$tail = (Get-Platform $plan)[-4..-1] -join ' > '
Add-Result 'With -RestoreDatabase: database, backup, restore, chat, in that order and last' ($tail -eq 'Database (PostgreSQL x3) > Off-site backup > Database loaded from the backup > Chat service (x3)') $tail
Add-Result 'With -RestoreDatabase: the tests still follow, Test-ChatService among them' ($plan[-1] -eq 'Test: Test-DatabaseLoginEscapes' -and $plan -contains 'Test: Test-ChatService') "$(@($plan -match '^Test: ').Count) tests"

$plan = Get-Plan @{ BackupBucket = 'b'; BackupRegion = 'r' }
$tail = (Get-Platform $plan)[-3..-1] -join ' > '
Add-Result 'Without -RestoreDatabase: database, chat, then backup' ($tail -eq 'Database (PostgreSQL x3) > Chat service (x3) > Off-site backup') $tail

$plan = Get-Plan @{}
Add-Result 'Without a bucket: no backup and no restore step' (-not ($plan -contains 'Off-site backup') -and -not ($plan -contains 'Database loaded from the backup') -and (Get-Platform $plan)[-1] -eq 'Chat service (x3)') ((Get-Platform $plan)[-1])

$plan = Get-Plan @{ RestoreDatabase = $true; BackupBucket = 'b'; BackupRegion = 'r'; StartAt = 'Database loaded from the backup' }
Add-Result '-StartAt the restore step resumes there, then chat and the tests' ($plan[0] -eq 'Database loaded from the backup' -and $plan[1] -eq 'Chat service (x3)' -and $plan.Count -eq 13) "$($plan[0]) > $($plan[1]) ... ($($plan.Count) steps)"

$plan = Get-Plan @{ RestoreDatabase = $true; BackupBucket = 'b'; BackupRegion = 'r'; StartAt = 'Off-site backup' }
Add-Result '-StartAt the backup step with -RestoreDatabase keeps backup, restore, chat' (($plan[0..2] -join ' > ') -eq 'Off-site backup > Database loaded from the backup > Chat service (x3)') ($plan[0..2] -join ' > ')

$plan = Get-Plan @{ BackupBucket = 'b'; BackupRegion = 'r'; StartAt = 'Chat service (x3)' }
Add-Result '-StartAt chat without -RestoreDatabase: chat, then backup, then tests' (($plan[0..1] -join ' > ') -eq 'Chat service (x3) > Off-site backup') ($plan[0..1] -join ' > ')

$plan = Get-Plan @{ StartAt = 'Database loaded from the backup' }
Add-Result '-StartAt a step this run does not have is refused with the list' ("$plan" -match "^ERROR: No step named 'Database loaded from the backup'") "$("$plan".Substring(0, [Math]::Min(90, "$plan".Length)))"

$plan = Get-Plan @{ RestoreDatabase = $true; BackupBucket = 'b'; BackupRegion = 'r'; StartAt = 'database loaded from the backup' }
Add-Result '-StartAt ignores capitals' ($plan[0] -eq 'Database loaded from the backup') $plan[0]

Complete-Test 'build-all-steps-check'
