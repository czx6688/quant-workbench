param(
    [Parameter(Mandatory)][string]$Queue,
    [Parameter(Mandatory)][ValidatePattern('^sha256:[a-f0-9]{64}$')][string]$Image,
    [switch]$Once,
    [int]$WaitSeconds = 180,
    [int]$ClientProcess = 0
)
$ErrorActionPreference = 'Stop'
$root = [IO.Directory]::CreateDirectory($Queue).FullName
if ($root.Contains(',')) { throw 'Docker bind paths cannot contain commas.' }
$lock = [IO.File]::Open((Join-Path $root '.host.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
function Is-Link([string]$Path) {
    return [bool]((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)
}
function Run-Task([IO.DirectoryInfo]$Task) {
    $out = Join-Path $Task.FullName 'output'
    if ((Is-Link $Task.FullName) -or (Is-Link $out) -or (Is-Link (Join-Path $out 'input.json'))) {
        throw 'Unexpected link in compute queue.'
    }
    $name = 'qw-offline-' + $Task.Name
    $argsList = @('run','--detach','--pull=never','--name',$name,'--network=none','--read-only',
        '--user=10001:10001','--cap-drop=ALL','--security-opt=no-new-privileges',
        '--cpus=1','--memory=1g','--pids-limit=64','--mount',("type=bind,src={0},dst=/output" -f $out))
    foreach ($suffix in 'csv','parquet') {
        $file = Join-Path $Task.FullName ("market." + $suffix)
        if (Test-Path -LiteralPath $file -PathType Leaf) {
            if (Is-Link $file) { throw 'Unexpected linked market input.' }
            $argsList += @('--mount',("type=bind,src={0},dst=/market.{1},readonly" -f $file,$suffix))
        }
    }
    $handle = docker @argsList $Image
    if ($LASTEXITCODE -or $handle -notmatch '^[a-f0-9]{64}$') { throw 'Could not create isolated container.' }
    try {
        $until = [DateTime]::UtcNow.AddSeconds(180)
        while ([DateTime]::UtcNow -lt $until) {
            if (Test-Path -LiteralPath (Join-Path $Task.FullName 'closed.json')) { throw 'Cancelled' }
            $state = docker inspect --format '{{.State.Status}} {{.State.ExitCode}}' $handle
            if ($LASTEXITCODE) { throw 'Cannot inspect container.' }
            if ($state -eq 'exited 0') {
                [IO.File]::WriteAllText((Join-Path $Task.FullName 'done'),'ok')
                return
            }
            if ($state -like 'exited *' -or $state -like 'dead *') { throw "Worker $state" }
            Start-Sleep -Milliseconds 400
        }
        throw 'Calculation timed out.'
    } finally {
        docker logs --tail 60 $handle *> (Join-Path $Task.FullName 'engine.log')
        docker rm -f $handle | Out-Null
    }
}
try {
    $deadline = [DateTime]::UtcNow.AddSeconds($WaitSeconds)
    do {
        if ($ClientProcess -and !(Get-Process -Id $ClientProcess -ErrorAction SilentlyContinue)) { throw 'Client exited before calculation.' }
        foreach ($candidate in Get-ChildItem -LiteralPath $root -Directory) {
            if ($candidate.Name -notmatch '^[a-f0-9]{32}$' -or (Is-Link $candidate.FullName)) { continue }
            if (!(Test-Path -LiteralPath (Join-Path $candidate.FullName 'ready.json'))) { continue }
            if (@('closed.json','done','failed') | Where-Object {Test-Path -LiteralPath (Join-Path $candidate.FullName $_)}) { continue }
            try { Run-Task $candidate }
            catch {
                [IO.File]::WriteAllText((Join-Path $candidate.FullName 'failed'),$_.Exception.Message)
                if ($Once) { throw }
            }
            if ($Once) { return }
        }
        Start-Sleep -Milliseconds 300
    } while (!$Once -or [DateTime]::UtcNow -lt $deadline)
    throw 'No compute request arrived before the deadline.'
} finally { $lock.Dispose() }
