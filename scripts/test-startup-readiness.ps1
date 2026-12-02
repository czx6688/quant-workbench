$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Test-WorkbenchReady.ps1')
$healthUrl = 'http://127.0.0.1:8000/api/v1/health/ready'
$webUrl = 'http://127.0.0.1:5173/'
$script:health = @{status='ready'; service='Quant Workbench'; version='0.1.0'; mode='local-research'}
$script:proxy = $script:health.Clone()
$script:page = 'Quant Workbench'
function Invoke-RestMethod($Uri, $TimeoutSec) {
    if ($Uri -eq $healthUrl) { return $script:health }
    return $script:proxy
}
function Invoke-WebRequest($Uri, [switch]$UseBasicParsing, $TimeoutSec) {
    return @{Content=$script:page}
}
function Assert($condition, $message) { if (-not $condition) { throw $message } }
Assert (Test-Ready) 'Current local-research mode must be ready.'
$script:health.mode = 'local-synthetic-only'
Assert (Test-Ready) 'Mode changes must not block readiness.'
$script:health.status = 'not_ready'
Assert (-not (Test-Ready)) 'Unready backend must fail.'
$script:health.status = 'ready'
$script:page = 'Other app'
Assert (-not (Test-Ready)) 'Wrong frontend must fail.'
$script:page = 'Quant Workbench'
$script:proxy.version = 'other'
Assert (-not (Test-Ready)) 'Mismatched proxy must fail.'
$script:proxy = $script:health.Clone()
$script:proxy.status = 'not_ready'
Assert (-not (Test-Ready)) 'Unready proxy must fail.'
Write-Host 'PASS: 6 startup readiness checks.'
