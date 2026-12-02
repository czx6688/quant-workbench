param([switch]$Routed)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$tag = [guid]::NewGuid().ToString('N')
$network = 'qw-fixture-' + $tag
$dir = [IO.Directory]::CreateDirectory((Join-Path $root ("var/rd-fixture-" + $tag))).FullName
$proposal = [IO.Directory]::CreateDirectory((Join-Path $dir 'proposal')).FullName
$compute = [IO.Directory]::CreateDirectory((Join-Path $dir 'compute')).FullName
$fixture = $null
$agent = $null
$client = $null
$image = docker image inspect -f '{{.Id}}' qw-qlib-calculation:integration
if ($LASTEXITCODE) { throw 'Missing compute image.' }
docker network create --internal $network | Out-Null
if ($LASTEXITCODE) { throw 'Cannot create test network.' }
try {
    $flags = @('--network',$network,'--read-only','--user','10001:10001','--cap-drop','ALL',
        '--security-opt=no-new-privileges','--cpus','1','--memory','2g','--pids-limit','128',
        '--tmpfs','/tmp:rw,nosuid,nodev,size=384m')
    $src = Join-Path $PSScriptRoot 'rd-model-fixture.py'
    $modelFlags = @()
    if (!$Routed) {
        $fixture = docker run -d @flags --network-alias model-fixture --mount "type=bind,src=$src,dst=/fixture.py,readonly" public.ecr.aws/docker/library/python:3.10-slim python /fixture.py
        if ($LASTEXITCODE) { throw 'Model fixture failed to start.' }
        $mockKey = [guid]::NewGuid().ToString('N')
        $modelFlags = @('-e',"OPENAI_API_KEY=$mockKey",'-e','CHAT_MODEL=gpt-4o','-e','EMBEDDING_MODEL=text-embedding-3-small','-e','OPENAI_API_BASE=http://model-fixture:8080/v1')
    }
    # Test the checked-out controller on the pinned, already-installed RD-Agent runtime.
    $service = Join-Path $root 'integrations/rdagent_adapter/service.py'
    if ($Routed) { $flags[1] = 'none' }
    $agent = docker run -d @flags --mount "type=bind,src=$service,dst=/opt/research/service.py,readonly" --mount "type=bind,src=$proposal,dst=/queue" @modelFlags -e LITELLM_LOCAL_MODEL_COST_MAP=True qw-rdagent-controller:integration
    if ($LASTEXITCODE) { throw 'Controller failed to start.' }
    $clientArgs = @('scripts/check-rdagent.py',('"' + $dir + '"'))
    if ($Routed) { $clientArgs += '--routed' }
    $client = Start-Process (Join-Path $root 'backend/.venv/Scripts/python.exe') -ArgumentList $clientArgs -WorkingDirectory $root -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $dir 'client.err') -RedirectStandardOutput (Join-Path $dir 'client.log')
    Write-Host "Evidence $dir"
    & (Join-Path $root 'integrations/rdagent_adapter/compute-host.ps1') -Queue $compute -Image $image -Once -WaitSeconds 180 -ClientProcess $client.Id
    if (!$client.WaitForExit(30000) -or $client.ExitCode -ne 0) { throw 'Workbench result ingestion failed.' }
    Get-Content (Join-Path $dir 'client.log')
} finally {
    if ($client -and !$client.HasExited) { $client.Kill($true) }
    if ($agent) { docker logs --tail 80 $agent *> (Join-Path $dir 'controller.log'); docker rm -f $agent | Out-Null }
    if ($fixture) { docker rm -f $fixture | Out-Null }
    docker network rm $network | Out-Null
}
