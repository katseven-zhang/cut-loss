$ErrorActionPreference = "Stop"
$url = "http://127.0.0.1:8765/"
$statusUrl = "${url}api/status"
$noBrowser = $env:STOCK_DASHBOARD_NO_BROWSER -eq "1"
$projectRoot = Split-Path -Parent $PSScriptRoot

function Test-ResearchServer {
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri $statusUrl | Out-Null
        return $true
    }
    catch {
        return $false
    }
}

function Open-ResearchDashboard {
    try {
        Start-Process $url
        return
    }
    catch {
        $browsers = @(
            "C:\Program Files\Google\Chrome\Application\chrome.exe",
            "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
        )
        foreach ($browser in $browsers) {
            if (Test-Path -LiteralPath $browser) {
                Start-Process -FilePath $browser -ArgumentList $url
                return
            }
        }
        throw "No browser could be started. Open $url manually."
    }
}

Set-Location -LiteralPath $projectRoot

if (Test-ResearchServer) {
    if (-not $noBrowser) {
        Open-ResearchDashboard
        Start-Sleep -Seconds 1
    }
    Write-Host "A-share Research Dashboard is already running at $url"
    exit 0
}

$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCommand) {
    Write-Host "Python 3 was not found." -ForegroundColor Red
    Write-Host "Install Python 3.10 or newer, then run this launcher again."
    Read-Host "Press Enter to close"
    exit 1
}

Write-Host "Starting A-share Research Dashboard..."
Write-Host "URL: $url"
Write-Host "Keep this window open. Close it to stop the service."
Write-Host ""

$appArguments = @("app.py")
if ($noBrowser) {
    $appArguments += "--no-browser"
}
& $pythonCommand.Source @appArguments
$exitCode = $LASTEXITCODE
if ($exitCode -ne 0) {
    Write-Host ""
    Write-Host "The service stopped with exit code $exitCode." -ForegroundColor Red
    Read-Host "Press Enter to close"
}
exit $exitCode
