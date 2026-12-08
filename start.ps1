[CmdletBinding()]
param(
    [ValidateSet('Local', 'Live')]
    [string]$Mode = 'Local',
    [ValidateRange(1024, 65535)]
    [int]$Port = 8765,
    [ValidateRange(0, 86400)]
    [int]$RunSeconds = 0,
    [string]$RadarStreamPath,
    [switch]$ConnectMqtt,
    [switch]$Recognize,
    [switch]$NoRecognize,
    [switch]$ValidateLive,
    [switch]$NoBrowser,
    [string]$Model
)

$ErrorActionPreference = 'Stop'
$addedSecrets = @()
$exitCode = 1
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($ValidateLive -and ($Mode -ne 'Live' -or $RunSeconds -ne 0)) {
        throw '-ValidateLive requires -Mode Live and cannot be combined with -RunSeconds.'
    }
    if ($RadarStreamPath -and $Mode -ne 'Live') { throw '-RadarStreamPath requires -Mode Live.' }
    if ($Recognize -and $NoRecognize) { throw 'Use either -Recognize or -NoRecognize, not both.' }
    $detectDrones = -not $NoRecognize
    if (-not $Model) {
        $finetuned = @('models/drone-yolo11s-finetuned-640.onnx',
                       'models/drone-yolo11s-finetuned-480.onnx',
                       'models/drone-yolo11n-finetuned-640.onnx',
                       'models/drone-yolo11n-finetuned-480.onnx') |
            Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        $Model = if ($finetuned) { $finetuned } else { 'models/drone-yolo11n-480.onnx' }
    }
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python) -or
            ($detectDrones -and -not (Test-Path -LiteralPath $Model))) {
        throw 'The workspace Python environment or drone detection model is missing. Run .\setup.ps1 first.'
    }
    & $python -B -c "import cv2, numpy, paho.mqtt.client, psutil; assert __import__('sys').version_info[:2] == (3, 12)"
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 or a dependency failed to load. Run .\setup.ps1.' }
    $ffmpeg = (Get-Command ffmpeg.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $ffmpeg) { throw 'FFmpeg is missing from PATH.' }
    $devices = & $ffmpeg.Source -hide_banner -devices 2>&1
    if ($LASTEXITCODE -ne 0 -or ($devices -join "`n") -notmatch '\bdshow\b') {
        throw 'FFmpeg could not run or lacks DirectShow support.'
    }
    if ($Mode -eq 'Live') {
        $encoders = & $ffmpeg.Source -hide_banner -encoders 2>&1
        if ($LASTEXITCODE -ne 0 -or ($encoders -join "`n") -notmatch '\blibx264\b') { throw 'FFmpeg needs libx264.' }
        $proxy = (Get-Command cloudflared.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1)
        if (-not $proxy) { throw 'cloudflared is missing from PATH.' }
        & $proxy.Source --version | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'cloudflared could not run.' }
    }
    $requiredSecrets = @()
    if ($Mode -eq 'Live') { $requiredSecrets += 'SKYWATCH_RTSP_PASSWORD' }
    if ($ConnectMqtt) { $requiredSecrets += 'SKYWATCH_MQTT_PASSWORD' }
    foreach ($name in $requiredSecrets) {
        if (-not [Environment]::GetEnvironmentVariable($name, 'Process')) {
            if ([Console]::IsInputRedirected) { throw "Open an interactive PowerShell console to enter $name at the masked prompt." }
            $secure = Read-Host "Enter $name" -AsSecureString
            try {
                if (-not $secure.Length) { throw "$name is required for the selected mode." }
                [Environment]::SetEnvironmentVariable($name, [Net.NetworkCredential]::new('', $secure).Password, 'Process')
                $addedSecrets += $name
            } finally { $secure.Dispose() }
        }
    }
    $arguments = @('-B', 'launch_runtime.py', '--mode', $Mode.ToLowerInvariant(),
                   '--port', $Port, '--parent', $PID, '--run-seconds', $RunSeconds)
    if ($ValidateLive) { $arguments += '--validate-live' }
    if ($ConnectMqtt) { $arguments += '--connect-mqtt' }
    if ($detectDrones) { $arguments += @('--recognize', '--model', $Model) }
    if ($NoBrowser) { $arguments += '--no-browser' }
    if ($RadarStreamPath) { $arguments += @('--radar-stream-path', $RadarStreamPath) }
    & $python @arguments
    $exitCode = $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine("GODEYE AI startup failed. " + $_.Exception.Message)
} finally {
    foreach ($name in $addedSecrets) {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
    Pop-Location
}
exit $exitCode
