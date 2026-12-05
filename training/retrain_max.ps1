[CmdletBinding()]
param(
    [string]$Source = 'training/data',
    [int]$TrainCap = 60000,
    [int]$ValCap = 6000,
    [int]$NegTrain = 4500,
    [int]$NegVal = 800,
    [int]$Epochs = 40,
    [int]$Batch = 32,
    [int]$Imgsz = 640,
    [int]$Workers = 8,
    [double]$Lr0 = 0.004,
    [int]$Patience = 12,
    [string]$Device = '0',
    [string]$Base = 'yolo11s.pt',
    [string]$MineModel = 'models/drone-yolo11n-finetuned-640.onnx',
    [string[]]$MineImages = @('training/negatives/val2017', 'runtime/diag'),
    [string[]]$NegativeDirs = @('training/negatives/val2017', 'runtime/diag'),
    [string]$ConfuserDir = 'training/confusers',
    [int]$ConfuserPerCategory = 350,
    [string]$Name = 'drone-full-s',
    [switch]$SkipMine,
    [switch]$SkipConfusers,
    [switch]$Rebuild
)

# Maximum-accuracy retrain: mine hard negatives with the current detector, build a curated
# set from the full official train/val split, train a larger YOLO11s model, export 480/640
# ONNX, and evaluate on the held-out test split.
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$python = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'))
$hardDir = Join-Path $PSScriptRoot 'hard_negatives'
try {
    New-Item -ItemType Directory -Force logs, runs | Out-Null

    if (-not (Test-Path $Source)) { throw "Source dataset not found: $Source" }
    $trainDir = Join-Path $Source 'images\train'
    $valDir = Join-Path $Source 'images\val'
    if (-not (Test-Path $trainDir) -or -not (Test-Path $valDir)) {
        throw "$Source is missing images/train or images/val. Download and extract the official train/val splits first."
    }
    Write-Host "source $Source train=$((Get-ChildItem $trainDir -File).Count) val=$((Get-ChildItem $valDir -File).Count)" -ForegroundColor Cyan

    if (-not $SkipMine -and (Test-Path $MineModel)) {
        $usableMine = @($MineImages | Where-Object { Test-Path $_ })
        if ($usableMine.Count -gt 0) {
            New-Item -ItemType Directory -Force $hardDir | Out-Null
            Write-Host 'Mining hard negatives with the current detector...' -ForegroundColor Cyan
            & $python training\mine_negatives.py --model $MineModel --images @usableMine `
                --out $hardDir --imgsz 640 --tiles 2 --conf 0.30 --max 4000 `
                *> training\logs\mine-negatives.log
            Get-Content training\logs\mine-negatives.log -Tail 3
            if ($LASTEXITCODE -ne 0) { Write-Warning 'Hard-negative mining failed; continuing without mined negatives.' }
        }
    }

    $usableNegatives = @($NegativeDirs | Where-Object { Test-Path $_ })
    $negArgs = @()
    $hasNegatives = $false

    $confuserCount = 0
    if (-not $SkipConfusers) {
        $annotationZip = Join-Path $PSScriptRoot 'negatives\annotations_trainval2017.zip'
        $cocoImages = Join-Path $PSScriptRoot 'negatives\val2017'
        if ((Test-Path $annotationZip) -and (Test-Path $cocoImages)) {
            Write-Host 'Collecting bird/aircraft/kite confuser negatives...' -ForegroundColor Cyan
            & $python training\collect_confusers.py --annotations $annotationZip `
                --images $cocoImages --out $ConfuserDir --per-category $ConfuserPerCategory `
                --crops-per-category ([Math]::Max($ConfuserPerCategory, 450)) `
                *> training\logs\collect-confusers.log
            Get-Content training\logs\collect-confusers.log -Tail 5
            if ($LASTEXITCODE -ne 0) { Write-Warning 'Confuser collection failed; continuing without them.' }
        } else {
            Write-Host 'COCO annotations or images missing; skipping confuser negatives.' -ForegroundColor Yellow
        }
    }
    if (Test-Path $ConfuserDir) {
        $confuserCount = (Get-ChildItem $ConfuserDir -File -Include '*.jpg', '*.png', '*.jpeg').Count
    }

    if ($NegTrain -gt 0) {
        $negArgs = @('--neg-train', $NegTrain, '--neg-val', $NegVal)
        if ($usableNegatives.Count -gt 0) {
            $negArgs += @('--negatives') + $usableNegatives
            $hasNegatives = $true
        }
        if ($confuserCount -gt 0) {
            $negArgs += @('--extra-negatives', $ConfuserDir)
            $hasNegatives = $true
        }
        if (Test-Path $hardDir) {
            $mined = (Get-ChildItem $hardDir -File -Filter '*.jpg').Count
            if ($mined -gt 0) {
                $priority = @($hardDir) + @($usableNegatives | Where-Object { $_ -like '*diag*' })
                $negArgs += @('--priority-negatives') + $priority
                $hasNegatives = $true
            }
        }
        if (-not $hasNegatives) {
            Write-Host 'No public negatives found; training on drone images only.' -ForegroundColor Yellow
            $negArgs = @()
        }
    }

    $curated = Join-Path $PSScriptRoot 'data_curated_full'
    $yaml = Join-Path $curated 'data.yaml'
    $stamp = Join-Path $curated '.negatives'
    $signature = "mined=$((Get-ChildItem $hardDir -File -Filter '*.jpg' -ErrorAction SilentlyContinue).Count);confusers=$confuserCount;neg=$NegTrain/$NegVal"
    $needBuild = $Rebuild -or -not (Test-Path $yaml) -or -not (Test-Path $stamp) -or
        ((Get-Content $stamp -Raw -ErrorAction SilentlyContinue).Trim() -ne $signature)
    if (-not $needBuild) {
        $builtTrain = (Get-ChildItem (Join-Path $curated 'images\train') -File).Count
        $want = [Math]::Min($TrainCap, (Get-ChildItem $trainDir -File).Count) + $NegTrain
        if ($builtTrain -lt $want - 1000) { $needBuild = $true }
    }
    if ($needBuild) {
        Write-Host 'Building curated dataset...' -ForegroundColor Cyan
        & $python training\build_dataset.py --source $Source --out $curated `
            --train-cap $TrainCap --val-cap $ValCap --test-cap 0 @negArgs
        if ($LASTEXITCODE -ne 0) { throw 'Dataset build failed.' }
        Set-Content -LiteralPath $stamp -Value $signature
    } else {
        Write-Host "Reusing $yaml" -ForegroundColor DarkGray
    }

    Write-Host "Training $Name from $Base" -ForegroundColor Cyan
    & $python training\train.py --model $Base --data "$curated\data.yaml" `
        --imgsz $Imgsz --epochs $Epochs --batch $Batch --device $Device --workers $Workers `
        --patience $Patience --lr0 $Lr0 --name $Name *> "training\logs\train-$Name.log"
    $trainExit = $LASTEXITCODE
    Get-Content "training\logs\train-$Name.log" -Tail 8
    if ($trainExit -ne 0) { throw "Training failed (exit $trainExit). See training\logs\train-$Name.log." }

    $best = Join-Path $PSScriptRoot "runs\$Name\weights\best.pt"
    if (-not (Test-Path $best)) { throw "Training finished without best weights: $best" }

    $archive = Join-Path $PSScriptRoot '..\models\archive'
    New-Item -ItemType Directory -Force $archive | Out-Null
    foreach ($size in @(480, 640)) {
        $dest = Join-Path $PSScriptRoot "..\models\drone-yolo11s-finetuned-$size.onnx"
        if (Test-Path -LiteralPath $dest) {
            Copy-Item -LiteralPath $dest -Destination (Join-Path $archive "drone-yolo11s-finetuned-$size-$((Get-Date).ToString('yyyyMMdd-HHmmss')).onnx") -Force
        }
        Write-Host "Exporting $size..." -ForegroundColor Cyan
        & $python -c "from ultralytics import YOLO; print(YOLO(r'$best').export(format='onnx', imgsz=$size, opset=12, simplify=True))"
        if ($LASTEXITCODE -ne 0) { throw "Export $size failed." }
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot "runs\$Name\weights\best.onnx") -Destination $dest -Force
        Write-Host "  $dest SHA256 $((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash)" -ForegroundColor Green
    }

    Write-Host 'Evaluating on the held-out test split...' -ForegroundColor Cyan
    foreach ($size in @(480, 640)) {
        $model = Join-Path $PSScriptRoot "..\models\drone-yolo11s-finetuned-$size.onnx"
        & $python training\evaluate.py --model $model --data "$curated\data.yaml" --split test `
            --device $Device --batch 16 --workers 4 --out "training\runs\heldout-11s-$size.json"
        if ($LASTEXITCODE -ne 0) { Write-Warning "Evaluation $size failed." }
    }
} finally {
    Pop-Location
}
