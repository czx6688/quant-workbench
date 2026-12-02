# Install only in the research environment. Run inside PowerShell.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'backend/.venv/Scripts/python.exe'
$target = Join-Path $root 'var/qlib-env'
$workerPython = Join-Path $target 'Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create the backend environment first.' }
$oldTemp, $oldTmp, $oldCache = $env:TEMP, $env:TMP, $env:UV_CACHE_DIR
try {
    $env:TEMP = [IO.Directory]::CreateDirectory((Join-Path $root 'var/build-temp')).FullName
    $env:TMP = $env:TEMP
    $env:UV_CACHE_DIR = Join-Path $root 'var/uv-cache'
    if (-not (Test-Path -LiteralPath $workerPython)) {
        uv venv $target --python $python
        if ($LASTEXITCODE) { throw 'Failed to create isolated environment' }
    }
    uv pip install --python $workerPython 'pyqlib @ git+https://github.com/microsoft/qlib.git@54355232463878d2eebb91fe0ee5fa7fa1f5976c'
    if ($LASTEXITCODE) { throw 'Failed to install pinned Qlib' }
} finally {
    $env:TEMP, $env:TMP, $env:UV_CACHE_DIR = $oldTemp, $oldTmp, $oldCache
}
