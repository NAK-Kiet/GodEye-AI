[CmdletBinding()]
param(
    [int]$Subset = 6000,
    [int]$Epochs = 12,
    [int]$Batch = 8,
    [int]$Imgsz = 640,
    [string]$Device = '0',
    [switch]$SkipDownload,
    [switch]$SkipBaseline
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '..\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Run .\setup.ps1 first'
}

& $python -c "import torch, ultralytics" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw 'Run .\training\setup-train.ps1 first'
}

if (-not $SkipDownload -and -not (Test-Path -LiteralPath (Join-Path $root 'data_download\test.tar'))) {
    & (Join-Path $root 'download_data.ps1') -Splits test -Models 640 -Weights
}

& $python (Join-Path $root 'prepare_data.py') --subset $Subset
if ($LASTEXITCODE -ne 0) { throw 'prepare_data failed' }

$split = Join-Path $root 'data_split'
& $python (Join-Path $root 'split_dataset.py') --roots (Join-Path $root 'data_subset') --out $split
if ($LASTEXITCODE -ne 0) { throw 'split_dataset failed' }

$data = Join-Path $split 'data.yaml'
if (-not $SkipBaseline) {
    & $python (Join-Path $root 'evaluate.py') --model (Join-Path $root 'data_download\yolo11n-drone-480.onnx') --data $data --device $Device
    & $python (Join-Path $root 'evaluate.py') --model (Join-Path $root 'data_download\yolo11n-drone-640.onnx') --data $data --device $Device
}

& $python (Join-Path $root 'train.py') --model (Join-Path $root 'data_download\drone-yolo11n-fresh-640.pt') --data $data --imgsz $Imgsz --epochs $Epochs --batch $Batch --device $Device --workers 4 --patience 5 --lr0 0.003 --export --copy-to-models
if ($LASTEXITCODE -ne 0) { throw 'training failed' }

$exported = Join-Path $root '..\models\drone-yolo11n-finetuned-640.onnx'
if (Test-Path -LiteralPath $exported) {
    & $python (Join-Path $root 'evaluate.py') --model $exported --data $data --device $Device
}
