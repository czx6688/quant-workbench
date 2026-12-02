param(
    [switch]$NoBrowser,
    [ValidateRange(0, 3600)][int]$StopAfterSeconds = 0
)

# Compatible with Windows PowerShell 5.1. ASCII source avoids legacy encoding issues.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $projectRoot 'backend'
$frontendDir = Join-Path $projectRoot 'frontend'
$pythonPath = Join-Path $backendDir '.venv\Scripts\python.exe'
$vitePath = Join-Path $frontendDir 'node_modules\vite\bin\vite.js'
$webUrl = 'http://127.0.0.1:5173/'
$healthUrl = 'http://127.0.0.1:8000/api/v1/health/ready'
$logDir = Join-Path $projectRoot 'var\logs'
$job = $null
$ownsMutex = $false
$exitStatus = 0

. (Join-Path $PSScriptRoot 'Test-WorkbenchReady.ps1')

function Assert-PortFree([int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $pending = $client.BeginConnect('127.0.0.1', $port, $null, $null)
        if ($pending.AsyncWaitHandle.WaitOne(500)) {
            try { $client.EndConnect($pending) } catch { return }
            throw "Port $port is already occupied. Stop the other service first. No process was terminated."
        }
    } finally { $client.Close() }
}

function Start-OwnedProcess([string]$executable, [string[]]$arguments, [string]$directory, [string]$name) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $outputLog = Join-Path $logDir "$stamp-$name.stdout.log"
    $errorLog = Join-Path $logDir "$stamp-$name.stderr.log"
    $process = Start-Process -FilePath $executable -ArgumentList $arguments -WorkingDirectory $directory `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput $outputLog -RedirectStandardError $errorLog
    try { $job.Add($process.Handle) }
    catch {
        if (-not $process.HasExited) { $process.Kill() }
        throw
    }
    Write-Host "  $name logs: $errorLog"
    return $process
}

# A named mutex prevents duplicate launches for the same checkout.
$hasher = [System.Security.Cryptography.SHA256]::Create()
$rootHash = [BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($projectRoot.ToLowerInvariant()))).Replace('-', '')
$hasher.Dispose()
$mutex = New-Object System.Threading.Mutex($false, "Local\QuantWorkbench-$rootHash")
try {
    try { $ownsMutex = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
    if (-not $ownsMutex) {
        Write-Host 'Quant Workbench is already starting or running. Waiting for readiness...'
        $deadline = (Get-Date).AddSeconds(60)
        while (-not (Test-Ready)) {
            if ((Get-Date) -gt $deadline) { throw "The existing launcher did not become ready. $script:readinessDetail Check its window and logs." }
            Start-Sleep -Milliseconds 500
        }
        if (-not $NoBrowser) { Start-Process $webUrl }
        Write-Host "Reusing existing workspace: $webUrl"
    } else {
        Write-Host 'Quant Workbench - local startup' -ForegroundColor Cyan
        if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Backend environment missing. In backend, run: uv sync --locked' }
        if (-not (Test-Path -LiteralPath $vitePath)) { throw 'Frontend dependencies missing. In frontend, run: npm.cmd ci' }
        $nodePath = (Get-Command node.exe -ErrorAction Stop).Source
        $nodeVersion = [version]((& $nodePath --version).Trim().TrimStart('v'))
        if ($nodeVersion -lt [version]'22.12') { throw 'Node.js 22.12 or newer is required.' }
        Assert-PortFree 8000
        Assert-PortFree 5173
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null

        # Windows closes the job handle even when the visible launcher window is closed.
        # KILL_ON_JOB_CLOSE then terminates only processes owned by this launch, including children.
        Add-Type -Path (Join-Path $PSScriptRoot 'ProcessJob.cs')
        $job = New-Object QuantWorkbench.ProcessJob
        Write-Host '[1/3] Applying database migrations...'
        $migration = Start-OwnedProcess $pythonPath @('-m', 'alembic', 'upgrade', 'head') $backendDir 'migration'
        if (-not $migration.WaitForExit(60000)) { throw 'Database migration timed out. See migration logs.' }
        $migration.Refresh()
        if ($migration.ExitCode -ne 0) { throw 'Database migration failed. See migration logs.' }

        Write-Host '[2/3] Starting backend and frontend...'
        $backend = Start-OwnedProcess $pythonPath @('-m', 'uvicorn', 'quant_workbench.main:app', '--host', '127.0.0.1', '--port', '8000') $backendDir 'backend'
        $frontend = Start-OwnedProcess $nodePath @(('"' + $vitePath + '"'), '--host', '127.0.0.1', '--port', '5173', '--strictPort') $frontendDir 'frontend'
        $deadline = (Get-Date).AddSeconds(60)
        while (-not (Test-Ready)) {
            if ($backend.HasExited -or $frontend.HasExited) { throw 'A service exited during startup. Check var\logs.' }
            if ((Get-Date) -gt $deadline) { throw "Services did not become ready within 60 seconds. $script:readinessDetail Check var\logs." }
            Start-Sleep -Milliseconds 500
        }
        Write-Host "[3/3] Ready: $webUrl" -ForegroundColor Green
        if (-not $NoBrowser) { Start-Process $webUrl }
        Write-Host 'Keep this window open. Close it or press Ctrl+C to stop both services.'
        Write-Host 'Double-click the launcher again to reopen the browser without starting duplicates.'
        $started = Get-Date
        while ($true) {
            if ($backend.HasExited -or $frontend.HasExited) { throw 'A service stopped unexpectedly. Check var\logs.' }
            if ($StopAfterSeconds -gt 0 -and ((Get-Date) - $started).TotalSeconds -ge $StopAfterSeconds) { break }
            Start-Sleep -Milliseconds 500
        }
    }
} catch {
    Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
    $exitStatus = 1
} finally {
    if ($null -ne $job) { $job.Dispose() }
    if ($ownsMutex) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
exit $exitStatus
