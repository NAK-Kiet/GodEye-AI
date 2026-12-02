$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 virtual environment creation failed.' }
    }
    & $python -m pip install --disable-pip-version-check -r requirements-photo.txt
    if ($LASTEXITCODE -ne 0) { throw 'Photo-recognition dependency installation failed.' }

    $modelRoot = 'models/clip-photo'
    $source = 'https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/d15189d7028b43f1d3e65039190477f6af591c2a'
    New-Item -ItemType Directory -Force $modelRoot | Out-Null

    function Install-Artifact($name, $remotePath, $checksum) {
        $destination = Join-Path $modelRoot $name
        if ((Test-Path -LiteralPath $destination) -and
            (Get-FileHash -LiteralPath $destination).Hash -eq $checksum) { return }
        $download = "$destination.part"
        & curl.exe --fail --location --silent --show-error --retry 2 "$source/${remotePath}?download=true" -o $download
        if ($LASTEXITCODE -ne 0) { throw "Could not download $name." }
        if ((Get-FileHash -LiteralPath $download).Hash -ne $checksum) {
            throw "SHA-256 verification failed for $name."
        }
        Move-Item -LiteralPath $download -Destination $destination -Force
    }

    Install-Artifact 'tokenizer.json' 'tokenizer.json' 'F7F3B7AF117D467B58374797691A6438D3E6B9E9CEF800DFD5DCED7F697A90CD'
    Install-Artifact 'model_quantized.onnx' 'onnx/model_quantized.onnx' '0898A3FACFDB27F0A041E57649B4989CFD094E4A0040D6AE75ED69917DFC7328'
} finally {
    Pop-Location
}
