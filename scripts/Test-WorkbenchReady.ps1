# Readiness depends on service status and proxy routing, not an informational mode label.
function Test-Ready {
    $script:readinessDetail = 'Backend readiness endpoint did not respond.'
    try {
        $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
        if ($health.status -ne 'ready' -or -not $health.service -or -not $health.version) {
            $script:readinessDetail = 'Backend returned an invalid or not-ready health response.'
            return $false
        }
        $script:readinessDetail = 'Frontend page did not respond.'
        $page = Invoke-WebRequest -Uri $webUrl -UseBasicParsing -TimeoutSec 2
        if (-not $page.Content.Contains('Quant Workbench')) {
            $script:readinessDetail = 'Frontend did not return the Quant Workbench page.'
            return $false
        }
        $script:readinessDetail = 'Frontend API proxy did not respond.'
        $proxy = Invoke-RestMethod -Uri ($webUrl + 'api/v1/health/ready') -TimeoutSec 2
        if ($proxy.status -ne 'ready' -or $proxy.service -ne $health.service -or $proxy.version -ne $health.version) {
            $script:readinessDetail = 'Frontend API proxy returned a different or not-ready backend.'
            return $false
        }
        $script:readinessDetail = 'Backend, frontend and API proxy are ready.'
        return $true
    } catch { return $false }
}
