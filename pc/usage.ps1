# Sends plan usage to the monitor, for the desktop app, which has no status line.
#
#   powershell -ExecutionPolicy Bypass -File pc\usage.ps1 -SignIn    once, to set up
#   powershell -ExecutionPolicy Bypass -File pc\usage.ps1 -Show      check it by hand
#
# Asks Claude Code itself, with its /usage command. That is a report, not a
# question to Claude, so it doesn't use up any of the plan. send-event.ps1 runs
# this every few minutes while Claude is busy.
param([switch]$SignIn, [switch]$Show, [string]$Exe)
$ErrorActionPreference = 'Stop'
$quiet = -not ($SignIn -or $Show)
try {
    . "$PSScriptRoot\send.ps1"
    if (-not $Exe) { $Exe = (Get-Command claude.exe -ErrorAction SilentlyContinue).Source }
    if (-not $Exe) {
        # the copy that comes with the desktop app, which moves with every update
        $Exe = Get-ChildItem "$env:LOCALAPPDATA\Claude-Data\*\claude-code\*\*\claude.exe" |
            Sort-Object LastWriteTime | Select-Object -Last 1 -ExpandProperty FullName
    }
    if (-not $Exe) { throw "Couldn't find Claude Code on this PC." }

    # Start clean: these describe the session whose hook we were started from.
    Get-ChildItem Env: | Where-Object { $_.Name -match '^(CLAUDE|ANTHROPIC)' -and $_.Name -ne 'CLAUDE_CONFIG_DIR' } |
        ForEach-Object { Remove-Item "Env:$($_.Name)" -ErrorAction SilentlyContinue }
    Set-Location $env:TEMP

    if ($SignIn) { & $Exe auth login --claudeai }

    # No hooks, or this would show up on the monitor as a session of its own.
    $settings = "$env:TEMP\claude-monitor-nohooks.json"
    '{"disableAllHooks":true}' | Set-Content $settings -Encoding ascii
    $five = $week = $null
    '' | & $Exe -p '/usage' --output-format stream-json --verbose --no-session-persistence `
        --strict-mcp-config --settings $settings | ForEach-Object {
        try { $message = $_ | ConvertFrom-Json } catch { return }
        foreach ($limit in @($message.usage_report.rate_limits.limits)) {
            if ($limit.kind -eq 'session') { $five = $limit.percent }
            if ($limit.kind -eq 'weekly_all') { $week = $limit.percent }
        }
    }
    if ($null -eq $five -and $null -eq $week) {
        throw 'Claude Code gave no plan usage. Run this again with -SignIn.'
    }
    Send-Monitor '/usage' (@{ five_hour = $five; week = $week } | ConvertTo-Json -Compress) 3000
    if (-not $quiet) { Write-Output "Sent to the monitor: 5h $five%, week $week%" }
} catch {
    if (-not $quiet) { Write-Output "Problem: $($_.Exception.Message)"; exit 1 }
}
exit 0
