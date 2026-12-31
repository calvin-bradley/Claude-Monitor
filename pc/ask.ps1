# Claude Code hook for permission requests and questions: lets the monitor's
# buttons answer.
#
# Claude Code shows its own prompt at the same time and takes whichever answer
# comes first. No answer, a wrong signature or any kind of error means this says
# nothing at all, which leaves the decision to you on the PC. An "allow" covers
# this one request only.
#
# For a permission request, only the tool name is sent. For a question, its text
# and option names are sent too, because the monitor has to show them.
$ErrorActionPreference = 'Stop'

# Asks the monitor and waits. Returns the answer, "gone" if it was settled on the PC, or
# nothing if there isn't one.
function Wait-Answer($Fields, $Until) {
    # A fresh random id each time, so an old answer can't be replayed
    $bytes = New-Object byte[] 16
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $id = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    $ask = $Fields + @{ id = $id } | ConvertTo-Json -Compress

    $failures = 0
    while ((Get-Date) -lt $Until -and $failures -lt 3) {
        try {
            $reply = Invoke-Monitor '/ask' $ask 5000
            $failures = 0
        } catch { $failures++; Start-Sleep -Milliseconds 500; continue }
        $answer = "$(($reply.Body | ConvertFrom-Json).decision)"
        if ((Get-Signature $reply.Token "answer`n$id`n$answer") -cne $reply.Sign) { return }
        if ($answer) { return $answer }
    }
    Send-Monitor '/ask' (@{ id = $id; end = $true } | ConvertTo-Json -Compress) 2000
}

function Write-Decision($Decision) {
    $json = @{ hookSpecificOutput = @{ hookEventName = 'PermissionRequest'; decision = $Decision } } |
        ConvertTo-Json -Compress -Depth 20
    # Plain ASCII, so accents and symbols survive whatever the console encoding is
    [regex]::Replace($json, '[^\x00-\x7F]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
}

try {
    . "$PSScriptRoot\send.ps1"
    $reader = New-Object IO.StreamReader ([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
    $in = $reader.ReadToEnd() | ConvertFrom-Json
    $about = @{
        session = $in.session_id; tool = $in.tool_name; agent = [bool]$in.agent_id
        project = if ($in.cwd) { Split-Path $in.cwd -Leaf } else { '' }
        mark = Get-Mark $in
    }
    $questions = @($in.tool_input.questions | Where-Object { $_ })
    $asking = $in.tool_name -eq 'AskUserQuestion'

    # Plans and pick-several questions need the PC. In a terminal, waiting here
    # could hold up the prompt. In all of these cases just raise the alert.
    $tricky = @($questions | Where-Object {
        $_.multiSelect -or @($_.options).Count -lt 2 -or @($_.options).Count -gt 4 })
    if ($env:CLAUDE_CODE_ENTRYPOINT -ne 'claude-desktop' -or $in.tool_name -eq 'ExitPlanMode' -or
        ($asking -and ($tricky.Count -or -not $questions.Count))) {
        Send-Monitor '/event' ($about + @{ event = 'PermissionRequest' } | ConvertTo-Json -Compress) 2000
        exit 0
    }

    $until = (Get-Date).AddSeconds(570)
    if ($asking) {
        $answers = [ordered]@{}
        for ($i = 0; $i -lt $questions.Count; $i++) {
            $labels = @($questions[$i].options | ForEach-Object { "$($_.label)" })
            $answer = Wait-Answer ($about + @{
                question = "$($questions[$i].question)"; options = $labels
                place = if ($questions.Count -gt 1) { "$($i + 1)/$($questions.Count)" } else { '' }
                more = $i -lt $questions.Count - 1
            }) $until
            if ($answer -notmatch '^[0-3]$' -or [int]$answer -ge $labels.Count) { exit 0 }
            $answers["$($questions[$i].question)"] = $labels[[int]$answer]
        }
        $in.tool_input | Add-Member answers ([pscustomobject]$answers) -Force
        Write-Decision @{ behavior = 'allow'; updatedInput = $in.tool_input }
    } else {
        $answer = Wait-Answer $about $until
        if ($answer -ceq 'allow') { Write-Decision @{ behavior = 'allow' } }
        if ($answer -ceq 'deny') {
            Write-Decision @{ behavior = 'deny'; message = 'The user pressed Deny on their desk monitor.' }
        }
    }
} catch { }
exit 0
