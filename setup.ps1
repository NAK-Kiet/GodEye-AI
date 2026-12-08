$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
        py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python virtual environment creation failed' }
    }
    & '.venv/Scripts/python.exe' -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed' }
    & '.venv/Scripts/python.exe' -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency check failed' }

    $expected = '18ED145BBD5CA83163ECF9E6513C8B6F36715749A13C377220FDC14117EE5F02'
    $model = 'models/drone-yolo11n-480.onnx'
    if (-not (Test-Path -LiteralPath $model)) {
        New-Item -ItemType Directory -Force -Path models | Out-Null
        $pending = 'models/drone-yolo11n-480.download.onnx'
        try {
            curl.exe -fLsS --retry 2 --max-time 180 -o $pending https://huggingface.co/pnt2110/anti_done/resolve/main/models/yolo11n-drone-480.onnx
            if ($LASTEXITCODE -ne 0) { throw 'Drone model download failed' }
            if ((Get-FileHash -LiteralPath $pending).Hash -ne $expected) { throw 'Drone model SHA-256 mismatch' }
            Move-Item -LiteralPath $pending -Destination $model
        } finally {
            Remove-Item -LiteralPath $pending -ErrorAction SilentlyContinue
        }
    }
    if ((Get-FileHash -LiteralPath $model).Hash -ne $expected) {
        throw 'Existing drone model does not match the verified SHA-256'
    }
    Write-Output 'GODEYE AI Python environment and drone detection model are ready'
} finally {
    Pop-Location
}
