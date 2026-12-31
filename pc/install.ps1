# Connects Claude Code on this PC to the monitor.
#
#   powershell -ExecutionPolicy Bypass -File pc\install.ps1 -Pi user@host
#   powershell -ExecutionPolicy Bypass -File pc\install.ps1            again later
#   powershell -ExecutionPolicy Bypass -File pc\install.ps1 -Remove
#
# Reads the token from the Pi over SSH, saves it in ~\.claude-monitor.json, and
# adds hooks and a status line to Claude Code's settings. Existing hooks are
# kept, an existing status line is left alone, and settings are backed up first.
param(
    [string]$Pi,
    [switch]$Remove,
    [string]$Settings = "$env:USERPROFILE\.claude\settings.json",
    [string]$Config = "$env:USERPROFILE\.claude-monitor.json",
    [string]$Token
)
$ErrorActionPreference = 'Stop'
$events = 'SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'PostToolUseFailure',
          'PermissionRequest', 'Notification', 'Stop', 'StopFailure', 'Interrupt', 'SessionEnd'
$utf8 = New-Object Text.UTF8Encoding $false

if (-not $Remove -and -not $Pi -and (Test-Path $Config)) {
    # Already connected: keep the address and token
    $known = Get-Content $Config -Raw | ConvertFrom-Json
    $url, $Token = $known.url, $known.token
} elseif (-not $Remove) {
    if (-not $Pi) { throw 'Say where the Pi is, for example: -Pi pi@raspberrypi.local' }
    if (-not $Token) {
        $Token = "$(ssh $Pi 'cat claude-monitor/token')".Trim()
        if (-not $Token) { throw "Couldn't read the token from $Pi. Is the monitor running there?" }
    }
    $url = "http://$(($Pi -split '@')[-1]):8787"
}

# Work out the new settings before writing anything
$json = [pscustomobject]@{}
if (Test-Path $Settings) {
    $text = [IO.File]::ReadAllText($Settings)
    if ($text.Trim()) { $json = $text | ConvertFrom-Json }
}
if (-not $json.PSObject.Properties['hooks']) {
    $json | Add-Member hooks ([pscustomobject]@{})
}

function Test-Ours($hook) {
    $text = "$($hook.command) $($hook.args)"
    $text -like '*send-event.ps1*' -or $text -like '*pc\ask.ps1*'
}

foreach ($name in @(@($json.hooks.PSObject.Properties.Name) + $events | Where-Object { $_ } | Select-Object -Unique)) {
    # drop any copies of ours from an earlier install, keep everything else
    $groups = @(foreach ($group in @($json.hooks.$name | Where-Object { $_ })) {
        $mine = @($group.hooks | Where-Object { Test-Ours $_ })
        if ($mine.Count) { $group.hooks = @($group.hooks | Where-Object { -not (Test-Ours $_) }) }
        if (-not $mine.Count -or $group.hooks.Count) { $group }
    })
    if (-not $Remove -and $name -in $events) {
        $asking = $name -eq 'PermissionRequest'
        $script = if ($asking) { 'ask.ps1' } else { 'send-event.ps1' }
        $hook = [ordered]@{
            type    = 'command'
            command = 'powershell.exe'
            args    = @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
                        (Join-Path $PSScriptRoot $script))
            timeout = if ($asking) { 600 } else { 5 }
        }
        # In the background, so Claude never waits. At exit it has to be in the
        # foreground or it would be cut off before it finished, and permission
        # requests need it there so the answer counts.
        if ($name -ne 'SessionEnd' -and -not $asking) { $hook.async = $true }
        $groups += [pscustomobject]@{ hooks = @([pscustomobject]$hook) }
    }
    if ($groups.Count) { $json.hooks | Add-Member $name $groups -Force }
    else { $json.hooks.PSObject.Properties.Remove($name) }
}
if (-not @($json.hooks.PSObject.Properties).Count) { $json.PSObject.Properties.Remove('hooks') }

$line = "$($json.statusLine.command)"
if ($Remove) {
    if ($line -like '*pc/statusline.ps1*') { $json.PSObject.Properties.Remove('statusLine') }
} elseif (-not $line -or $line -like '*pc/statusline.ps1*') {
    $path = (Join-Path $PSScriptRoot 'statusline.ps1').Replace('\', '/')
    $json | Add-Member statusLine ([pscustomobject]@{
        type = 'command'
        command = "powershell -NoProfile -ExecutionPolicy Bypass -File `"$path`""
    }) -Force
} else {
    Write-Warning 'You already have a status line, so it was left alone. The usage bars need pc/statusline.ps1.'
}

if (Test-Path $Settings) {
    $backup = "$Settings.$(Get-Date -Format 'yyyyMMdd-HHmmss').bak"
    Copy-Item $Settings $backup
    Write-Output "Backed up settings to $backup"
} else {
    New-Item -ItemType Directory -Force (Split-Path $Settings) | Out-Null
}
[IO.File]::WriteAllText($Settings, ($json | ConvertTo-Json -Depth 100), $utf8)

if ($Remove) {
    Remove-Item $Config -ErrorAction SilentlyContinue
    Write-Output 'Removed. Restart Claude Code to finish.'
} else {
    [IO.File]::WriteAllText($Config, (@{ url = $url; token = $Token } | ConvertTo-Json), $utf8)
    Write-Output "Connected to $url. Restart Claude Code to finish."
}
