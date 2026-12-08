[CmdletBinding()]
param(
    [ValidateSet('Local', 'Live')]
    [string]$Mode = 'Live',
    [string]$RadarStreamPath = 'factory.io/Kaine/skywatch_simulated_radar',
    [ValidateRange(1024, 65535)]
    [int]$Port = 8765,
    [ValidateRange(0, 86400)]
    [int]$RunSeconds = 0,
    [string]$Model,
    [ValidateRange(1, 128)]
    [int]$Batch = 16,
    [string]$Device = '0',
    [switch]$SkipTests,
    [switch]$SkipEval,
    [switch]$NoBrowser
)

# One-shot runner: tests -> full test set + held-out slice eval -> launch localhost + AIoT.
$ErrorActionPreference = 'Stop'
$exitCode = 1
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw 'The workspace Python environment is missing. Run .\setup.ps1 first.'
    }

    if (-not $Model) {
        $Model = @('models/drone-yolo11s-finetuned-640.onnx',
                   'models/drone-yolo11s-finetuned-480.onnx',
                   'models/drone-yolo11n-finetuned-640.onnx',
                   'models/drone-yolo11n-finetuned-480.onnx') |
            Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (-not $Model) { $Model = 'models/drone-yolo11n-480.onnx' }
    }
    if (-not (Test-Path -LiteralPath $Model)) {
        throw "Detector model not found: $Model. Run .\setup.ps1 or pass -Model."
    }
    Write-Host "Model: $Model" -ForegroundColor Cyan

    if (-not $SkipTests) {
        Write-Host '[1/3] Unit tests' -ForegroundColor Cyan
        & $python -m unittest test_skywatch
        if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed. Fix them before running the live app.' }
    } else {
        Write-Host '[1/3] Unit tests skipped' -ForegroundColor DarkGray
    }

    if (-not $SkipEval) {
        Write-Host '[2/3] Evaluating on the held-out drone test split' -ForegroundColor Cyan
        Write-Host '      Evaluation runs first so the live detector has the whole GPU.' -ForegroundColor DarkGray
        $stem = [System.IO.Path]::GetFileNameWithoutExtension($Model)
        # Prefer the full official test split once it has been built; otherwise use the
        # 2,166-image held-out subset. Both are disjoint from the training images.
        $benchmark = if (Test-Path -LiteralPath 'training/data_curated_full/data.yaml') {
            'training/data_curated_full/data.yaml'
        } else {
            'training/data_curated/data.yaml'
        }
        # The curated set keeps public non-drone negatives out of scoring so mAP reflects drones.
        $datasets = @(
            @{ Name = 'test'; Data = $benchmark; Out = "training/runs/eval-heldout-$stem.json" }
        )
        foreach ($d in $datasets) {
            if (-not (Test-Path -LiteralPath $d.Data)) {
                Write-Warning "Skipping $($d.Name): $($d.Data) is missing."
                continue
            }
            Write-Host "  -> $($d.Name): $($d.Data)" -ForegroundColor Yellow
            & $python training/evaluate.py --model $Model --data $d.Data --split test `
                --device $Device --batch $Batch --workers 4 --out $d.Out
            if ($LASTEXITCODE -ne 0) { Write-Warning "Evaluation failed for $($d.Name)." }
        }
        Write-Host '  Results:' -ForegroundColor Cyan
        foreach ($d in $datasets) {
            if (Test-Path -LiteralPath $d.Out) {
                $m = (Get-Content -Raw -LiteralPath $d.Out | ConvertFrom-Json).metrics
                '{0,-6} P {1:N3}  R {2:N3}  mAP50 {3:N3}  mAP50-95 {4:N3}' -f `
                    $d.Name, $m.'metrics/precision(B)', $m.'metrics/recall(B)', `
                    $m.'metrics/mAP50(B)', $m.'metrics/mAP50-95(B)'
                Write-Host "    saved $($d.Out)" -ForegroundColor DarkGray
            }
        }
    } else {
        Write-Host '[2/3] Evaluation skipped' -ForegroundColor DarkGray
    }

    Write-Host "[3/3] Starting GODEYE AI in $Mode mode (localhost dashboard + Factory-AIoT)" -ForegroundColor Cyan
    $launchArgs = @{
        Mode        = $Mode
        Port        = $Port
        RunSeconds  = $RunSeconds
        Model       = $Model
    }
    if ($Mode -eq 'Live' -and $RadarStreamPath) {
        $launchArgs.RadarStreamPath = $RadarStreamPath
    }
    if ($NoBrowser) { $launchArgs.NoBrowser = $true }
    & (Join-Path $PSScriptRoot 'start.ps1') @launchArgs
    $exitCode = $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine('run-all failed. ' + $_.Exception.Message)
} finally {
    Pop-Location
}
exit $exitCode
