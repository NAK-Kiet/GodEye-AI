[CmdletBinding()]
param(
    [string]$Source = 'training/data_split_full',
    [int]$TrainCap = 30000,
    [int]$ValCap = 3000,
    [int]$NegTrain = 3000,
    [int]$NegVal = 600,
    [int]$Epochs = 30,
    [int]$Batch = 24,
    [int]$Imgsz = 640,
    [string]$Device = '0',
    [string]$Base = 'training/runs/drone-finetune-hardneg2/weights/best.pt',
    [string]$Name = 'drone-full',
    [string[]]$NegativeDirs = @('training/negatives/val2017', 'runtime/diag', 'runtime/diag-run6'),
    [switch]$Rebuild
)

# Retrain a strict drone-only detector, then export 480/640 ONNX and evaluate.
# Positives are drone images; negatives are public people/scene images plus room frames with
# empty labels, so faces, heads, animals, and furniture are learned as "not a drone".
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$python = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'))
try {
    New-Item -ItemType Directory -Force logs, runs | Out-Null

    if (-not (Test-Path $Source)) { throw "Source dataset not found: $Source" }
    $trainDir = Join-Path $Source 'images\train'
    $valDir = Join-Path $Source 'images\val'
    if (-not (Test-Path $trainDir) -or -not (Test-Path $valDir)) {
        throw "$Source is missing images/train or images/val."
    }
    $trainCount = (Get-ChildItem $trainDir -File).Count
    $valCount = (Get-ChildItem $valDir -File).Count
    Write-Host "source $Source train=$trainCount val=$valCount" -ForegroundColor Cyan

    $negArgs = @()
    $usableNegatives = @($NegativeDirs | Where-Object { Test-Path $_ })
    if ($usableNegatives.Count -gt 0 -and $NegTrain -gt 0) {
        $negArgs = @('--negatives') + $usableNegatives + @('--neg-train', $NegTrain, '--neg-val', $NegVal)
    } else {
        Write-Host 'No public negatives found; training on drone images only.' -ForegroundColor Yellow
    }

    $curated = Join-Path $PSScriptRoot 'data_curated'
    $yaml = Join-Path $curated 'data.yaml'
    $needBuild = $Rebuild -or -not (Test-Path $yaml)
    if (-not $needBuild) {
        $builtTrain = (Get-ChildItem (Join-Path $curated 'images\train') -File).Count
        $want = [Math]::Min($TrainCap, $trainCount) + $NegTrain
        if ($builtTrain -lt $want) { $needBuild = $true }
    }
    if ($needBuild) {
        Write-Host 'Building curated dataset...' -ForegroundColor Cyan
        & $python training\build_dataset.py --source $Source --out training\data_curated `
            --train-cap $TrainCap --val-cap $ValCap --test-cap 0 @negArgs
        if ($LASTEXITCODE -ne 0) { throw 'Dataset build failed.' }
    } else {
        Write-Host "Reusing $yaml" -ForegroundColor DarkGray
    }

    if (-not (Test-Path -LiteralPath $Base)) { throw "Base weights not found: $Base" }
    Write-Host "Training $Name from $Base" -ForegroundColor Cyan
    & $python training\train.py --model $Base --data training\data_curated\data.yaml `
        --imgsz $Imgsz --epochs $Epochs --batch $Batch --device $Device --workers 4 `
        --patience 8 --lr0 0.005 --name $Name `
        *> "training\logs\train-$Name.log"
    $trainExit = $LASTEXITCODE
    Get-Content "training\logs\train-$Name.log" -Tail 6
    if ($trainExit -ne 0) { throw "Training failed (exit $trainExit). See training\logs\train-$Name.log." }

    $best = Join-Path $PSScriptRoot "runs\$Name\weights\best.pt"
    if (-not (Test-Path $best)) { throw "Training finished without best weights: $best" }

    $archive = Join-Path $PSScriptRoot '..\models\archive'
    New-Item -ItemType Directory -Force $archive | Out-Null
    foreach ($size in @(480, 640)) {
        $dest = Join-Path $PSScriptRoot "..\models\drone-yolo11n-finetuned-$size.onnx"
        if (Test-Path -LiteralPath $dest) {
            Copy-Item -LiteralPath $dest -Destination (Join-Path $archive "drone-yolo11n-finetuned-$size-$((Get-Date).ToString('yyyyMMdd-HHmmss')).onnx") -Force
        }
        Write-Host "Exporting $size..." -ForegroundColor Cyan
        & $python -c "from ultralytics import YOLO; print(YOLO(r'$best').export(format='onnx', imgsz=$size, opset=12, simplify=True))"
        if ($LASTEXITCODE -ne 0) { throw "Export $size failed." }
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot "runs\$Name\weights\best.onnx") -Destination $dest -Force
        $hash = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash
        Write-Host "  $dest SHA256 $hash" -ForegroundColor Green
    }

    Write-Host 'Evaluating on the held-out drone test split...' -ForegroundColor Cyan
    foreach ($size in @(480, 640)) {
        $model = Join-Path $PSScriptRoot "..\models\drone-yolo11n-finetuned-$size.onnx"
        & $python training\evaluate.py --model $model --data training\data_curated\data.yaml --split test `
            --device $Device --batch 16 --workers 4 --out "training\runs\heldout-11n-$size.json"
        if ($LASTEXITCODE -ne 0) { Write-Warning "Evaluation $size failed." }
    }
} finally {
    Pop-Location
}
