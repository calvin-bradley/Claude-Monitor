# Claude Code hook: tells the monitor what just happened.
# Sends only the event, tool name, session id and project folder name. Never
# prompts, code, commands or file paths. Always exits 0 and stays quiet, so the
# monitor being off can't get in Claude's way.
$ErrorActionPreference = 'Stop'
try {
    . "$PSScriptRoot\send.ps1"
    $reader = New-Object IO.StreamReader ([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
    $in = $reader.ReadToEnd() | ConvertFrom-Json

    $body = @{
        event        = $in.hook_event_name
        session      = $in.session_id
        project      = if ($in.cwd) { Split-Path $in.cwd -Leaf } else { '' }
        tool         = $in.tool_name
        notification = $in.notification_type
        agent        = [bool]$in.agent_id
        background   = @($in.background_tasks | Where-Object { $_ }).Count
        mark         = if ($in.hook_event_name -like 'PostToolUse*') { Get-Mark $in } else { '' }
    } | ConvertTo-Json -Compress

    Send-Monitor '/event' $body 2000

    # Now and then, refresh the usage bars too, in a process of its own
    $stamp = "$env:TEMP\claude-monitor-refresh.txt"
    $last = if (Test-Path $stamp) { (Get-Item $stamp).LastWriteTime } else { [datetime]::MinValue }
    if (((Get-Date) - $last).TotalMinutes -ge 5) {
        Set-Content $stamp ''
        Start-Process powershell.exe -WindowStyle Hidden -ArgumentList (
            "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$PSScriptRoot\usage.ps1`"")
    }
} catch { }
exit 0
