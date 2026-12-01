# Programs such as kubectl, helm and ssh report failure through an exit code. Windows PowerShell does not
# treat that as an error, so a script would carry on past a failed step. Call this straight after each one.
function Assert-Ok([string] $What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
}
