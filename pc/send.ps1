# Shared by the other scripts: sends signed messages to the monitor.
# The token is only used to sign. It is never sent.

function Get-Signature($Token, $Text) {
    $hmac = New-Object Security.Cryptography.HMACSHA256 (, [Text.Encoding]::UTF8.GetBytes($Token))
    -join ($hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes($Text)) | ForEach-Object { $_.ToString('x2') })
}

# Marks which tool call this is, so the monitor can tell when one it is asking about has
# already run. It is a keyed fingerprint: it gives away nothing about the call.
function Get-Mark($In) {
    $token = (Get-Content "$env:USERPROFILE\.claude-monitor.json" -Raw | ConvertFrom-Json).token
    # The answers get added to a question once it has run, so go by the name alone
    $what = if ($In.tool_name -eq 'AskUserQuestion') { '' }
            else { ConvertTo-Json $In.tool_input -Compress -Depth 20 }
    (Get-Signature $token "mark`n$($In.tool_name)`n$what").Substring(0, 24)
}

# Returns the reply and its signature, as sent by the monitor
function Invoke-Monitor($Path, $Json, $Timeout) {
    $config = Get-Content "$env:USERPROFILE\.claude-monitor.json" -Raw | ConvertFrom-Json
    $uri = New-Object UriBuilder "$($config.url)$Path"
    # The monitor listens on IPv4. A .local name often gives an IPv6 address
    # first, and Windows spends two seconds on that before trying the next.
    $address = [Net.Dns]::GetHostAddresses($uri.Host) |
        Where-Object { $_.AddressFamily -eq 'InterNetwork' } | Select-Object -First 1
    if ($address) { $uri.Host = "$address" }

    $request = [Net.HttpWebRequest]::Create($uri.Uri)
    $request.Method = 'POST'
    $request.Proxy = $null
    $request.Timeout = $Timeout
    $request.ContentType = 'application/json'
    $request.ServicePoint.Expect100Continue = $false
    $request.Headers.Add('X-Sign', (Get-Signature $config.token "$Path`n$Json"))
    $bytes = [Text.Encoding]::UTF8.GetBytes($Json)
    $request.ContentLength = $bytes.Length
    $stream = $request.GetRequestStream()
    $stream.Write($bytes, 0, $bytes.Length)
    $stream.Close()
    $response = $request.GetResponse()
    try {
        $reader = New-Object IO.StreamReader $response.GetResponseStream()
        [pscustomobject]@{ Body = $reader.ReadToEnd(); Sign = $response.Headers['X-Sign']; Token = $config.token }
    } finally { $response.Close() }
}

function Send-Monitor($Path, $Json, $Timeout) {
    Invoke-Monitor $Path $Json $Timeout | Out-Null
}
