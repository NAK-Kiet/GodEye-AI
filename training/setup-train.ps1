[CmdletBinding()]
param(
    [switch]$Cpu
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Run .\setup.ps1 first to create the virtual environment'
}

if ($Cpu) {
    & $python -m pip install --disable-pip-version-check torch torchvision
} else {
    & $python -m pip install --disable-pip-version-check torch torchvision --index-url https://download.pytorch.org/whl/cu124
}
if ($LASTEXITCODE -ne 0) { throw 'torch install failed' }

& $python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements-train.txt')
if ($LASTEXITCODE -ne 0) { throw 'training requirements install failed' }

& $python -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"
