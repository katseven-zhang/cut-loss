param([switch]$WhatIf)

$ErrorActionPreference = "Stop"
$listeners = @{}

foreach ($line in (& netstat.exe -ano -p tcp)) {
    if ($line -notmatch "^\s*TCP\s+(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)\s+\S+\s+LISTENING\s+(\d+)\s*$") {
        continue
    }
    $port = [int]$Matches[1]
    $processId = [int]$Matches[2]
    if ($port -ge 8765 -and $port -le 8784) {
        if (-not $listeners.ContainsKey($port)) {
            $listeners[$port] = @()
        }
        $listeners[$port] += $processId
    }
}

$stopped = $false
foreach ($port in @($listeners.Keys)) {
    $url = "http://127.0.0.1:${port}/api/status"
    try {
        $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 -Uri $url
        $serverHeader = [string]$response.Headers["Server"]
        if ($serverHeader -notlike "AResearch/*") {
            continue
        }

        $processIds = @($listeners[$port] | Select-Object -Unique)
        if ($WhatIf) {
            Write-Host "Would stop A-share Research Dashboard on port $port (PID: $($processIds -join ', '))."
            $stopped = $true
            continue
        }

        foreach ($processId in $processIds) {
            Stop-Process -Id $processId -Force -ErrorAction Stop
        }
        Write-Host "Stopped A-share Research Dashboard on port $port."
        $stopped = $true
    }
    catch {
        continue
    }
}

if (-not $stopped) {
    Write-Host "A-share Research Dashboard is not running."
}

Start-Sleep -Seconds 1
exit 0
