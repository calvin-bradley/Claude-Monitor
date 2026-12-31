# Claude Code status line: shows usage in the terminal and sends the two
# percentages to the monitor when they change.
$ErrorActionPreference = 'Stop'
try {
    $reader = New-Object IO.StreamReader ([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
    $in = $reader.ReadToEnd() | ConvertFrom-Json
    $five = $in.rate_limits.five_hour.used_percentage
    $week = $in.rate_limits.seven_day.used_percentage

    $parts = @($in.model.display_name)
    if ($null -ne $five) { $parts += '5h {0:N0}%' -f $five }
    if ($null -ne $week) { $parts += 'week {0:N0}%' -f $week }
    Write-Output (($parts | Where-Object { $_ }) -join '  |  ')

    if ($null -ne $five -or $null -ne $week) {
        $body = @{ five_hour = $five; week = $week } | ConvertTo-Json -Compress
        # Resend at least once a minute, in case the monitor has restarted.
        $seen = "$env:TEMP\claude-monitor-usage.txt"
        $old = if (Test-Path $seen) { Get-Item $seen }
        $fresh = $old -and ((Get-Date) - $old.LastWriteTime).TotalSeconds -lt 60
        if (-not ($fresh -and (Get-Content $seen -Raw).Trim() -eq $body)) {
            Set-Content $seen $body
            . "$PSScriptRoot\send.ps1"
            Send-Monitor '/usage' $body 1000
        }
    }
} catch { }
exit 0
