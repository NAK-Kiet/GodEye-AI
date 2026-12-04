[CmdletBinding()]
param(
    [ValidateSet('train', 'val', 'test')]
    [string[]]$Splits = @('train', 'val', 'test'),
    [switch]$SourceArchives,
    [ValidateSet('480', '640')]
    [string[]]$Models = @('640'),
    [switch]$Extract,
    [switch]$Weights,
    [string]$Root = $PSScriptRoot
)

$ErrorActionPreference = 'Stop'
$base = 'https://huggingface.co/pnt2110/anti_done/resolve/main'
$download = Join-Path $Root 'data_download'
$data = Join-Path $Root 'data'
New-Item -ItemType Directory -Force -Path $download, $data | Out-Null

function Get-Remote {
    param([string]$Relative, [string]$OutPath)
    if (Test-Path -LiteralPath $OutPath) {
        $existing = (Get-Item -LiteralPath $OutPath).Length
        if ($existing -gt 0) {
            Write-Host "skip $Relative ($([math]::Round($existing/1MB,1)) MB)"
            return
        }
    }
    $url = "$base/$Relative"
    Write-Host "download $url"
    curl.exe -fL --retry 3 -C - -o $OutPath $url
    if ($LASTEXITCODE -ne 0) { throw "download failed: $Relative" }
}

foreach ($split in $Splits) {
    $archive = Join-Path $download "$split.tar"
    Get-Remote "dataset_archives/data_train/$split.tar" $archive
    if ($Extract) {
        Write-Host "extract $split.tar"
        tar.exe -xf $archive -C $data
        if ($LASTEXITCODE -ne 0) { throw "extract failed: $split.tar" }
    }
}

foreach ($name in 'data.yaml', 'manifest.json', 'license_ledger.json', 'import_archives_manifest.json') {
    Get-Remote "dataset_archives/data_train/$name" (Join-Path $download $name)
}

if ($SourceArchives) {
    foreach ($name in 'Anti-UAV300.tar', 'DUT-Anti-UAV.tar', 'UAV-CB.tar', 'Halmstad-Drone.tar',
                      'Drone-vs-Bird.tar', 'my_dataset.tar.xz', 'extracted_20260930.tar.gz',
                      'legacy_local_20260930.tar.gz') {
        Get-Remote "dataset_archives/import_data_rar/$name" (Join-Path $download $name)
    }
}

foreach ($size in $Models) {
    $out = Join-Path $download "yolo11n-drone-$size.onnx"
    Get-Remote "models/yolo11n-drone-$size.onnx" $out
    $hash = (Get-FileHash -LiteralPath $out -Algorithm SHA256).Hash
    Write-Host "yolo11n-drone-$size.onnx SHA256 $hash"
}

if ($Weights) {
    foreach ($name in 'drone-yolo11n-fresh-640.pt', 'drone-yolo26n-fresh-640.pt') {
        Get-Remote "web/models/$name" (Join-Path $download $name)
    }
}

Write-Host "done: $download"
