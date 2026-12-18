[CmdletBinding()]
param(
    [int]$HealthTimeoutSeconds = 0,
    [string]$ProjectName = $(if ([string]::IsNullOrWhiteSpace($env:COMPOSE_PROJECT_NAME)) { 'paylink' } else { $env:COMPOSE_PROJECT_NAME }),
    [switch]$SimulateFailure
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:DefaultHealthTimeoutSeconds = 180
$script:PollIntervalSeconds = 5
$script:HttpTimeoutSeconds = 5
$script:HealthDetails = ''

if ($HealthTimeoutSeconds -eq 0) {
    $HealthTimeoutSeconds = $script:DefaultHealthTimeoutSeconds
}
if ($HealthTimeoutSeconds -lt 1) {
    Write-Output 'Health timeout must be a positive number of seconds.'
    exit 2
}

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $repositoryRoot
$env:COMPOSE_PROJECT_NAME = $ProjectName
$deadline = [DateTime]::UtcNow.AddSeconds($HealthTimeoutSeconds)
$endpointPath = '/health'
if ($SimulateFailure) {
    $endpointPath = '/__paylink_simulated_failure__'
    Write-Output 'SIMULATED FAILURE (demo only)'
}

function Invoke-DockerCommand {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments,
        [switch]$AllowFailure,
        [switch]$Quiet
    )

    $previousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = @(& docker @Arguments 2>&1)
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }
    foreach ($line in $output) {
        if (-not $Quiet) {
            Write-Host ([string]$line)
        }
    }
    if ($exitCode -ne 0 -and -not $AllowFailure) {
        throw "docker $($Arguments -join ' ') failed with exit code $exitCode."
    }
    return [pscustomobject]@{
        ExitCode = $exitCode
        Output   = $output
    }
}

function Get-ServiceState {
    param([Parameter(Mandatory = $true)][string]$Service)

    $idResult = Invoke-DockerCommand -Arguments @('compose', 'ps', '-q', $Service) -AllowFailure -Quiet
    if ($idResult.ExitCode -ne 0) {
        return $null
    }
    $containerId = (@($idResult.Output | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ }) | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace($containerId)) {
        return $null
    }

    $inspectResult = Invoke-DockerCommand -Arguments @(
        'inspect',
        '--format',
        '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.State.Running}}|{{.RestartCount}}',
        $containerId
    ) -AllowFailure -Quiet
    if ($inspectResult.ExitCode -ne 0) {
        return $null
    }
    $stateLine = (@($inspectResult.Output | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ }) | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace($stateLine)) {
        return $null
    }
    $parts = $stateLine -split '\|'
    if ($parts.Count -ne 3) {
        return $null
    }
    $restartCount = 0
    if (-not [int]::TryParse($parts[2], [ref]$restartCount)) {
        return $null
    }
    return [pscustomobject]@{
        Health       = $parts[0]
        Running      = ($parts[1] -eq 'true')
        RestartCount = $restartCount
    }
}

function Get-HttpResponse {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][int]$TimeoutSeconds
    )

    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:8000$Path" -TimeoutSec $TimeoutSeconds
        return [pscustomobject]@{
            StatusCode = [int]$response.StatusCode
            Content    = [string]$response.Content
        }
    }
    catch [System.Net.WebException] {
        $statusCode = 0
        if ($_.Exception.Response) {
            $statusCode = [int]$_.Exception.Response.StatusCode
        }
        return [pscustomobject]@{
            StatusCode = $statusCode
            Content    = ''
        }
    }
}

function Get-QueueConsumers {
    $result = Invoke-DockerCommand -Arguments @(
        'compose', 'exec', '-T',
        'rabbitmq', 'rabbitmqctl', 'list_queues', 'name', 'consumers'
    ) -AllowFailure -Quiet
    $queues = @{
        'notifications.payment_events' = -1
        'reconciliation.requests' = -1
    }
    if ($result.ExitCode -eq 0) {
        foreach ($line in $result.Output) {
            $match = [regex]::Match([string]$line, '^\s*(notifications\.payment_events|reconciliation\.requests)\s+(\d+)\s*$')
            if ($match.Success) {
                $queues[$match.Groups[1].Value] = [int]$match.Groups[2].Value
            }
        }
    }
    return $queues
}

$workerRestartCounts = @{}
$workerRestartIncreased = @{}
$lastDetails = 'Health checks have not completed.'
$healthy = $false

do {
    $remainingSeconds = [Math]::Ceiling(($deadline - [DateTime]::UtcNow).TotalSeconds)
    if ($remainingSeconds -le 0) {
        break
    }
    $db = Get-ServiceState -Service 'db'
    $rabbitmq = Get-ServiceState -Service 'rabbitmq'
    $app = Get-ServiceState -Service 'app'
    $notificationsWorker = Get-ServiceState -Service 'notifications-worker'
    $reconciliationWorker = Get-ServiceState -Service 'reconciliation-worker'

    foreach ($worker in @(
        [pscustomobject]@{ Name = 'notifications-worker'; State = $notificationsWorker },
        [pscustomobject]@{ Name = 'reconciliation-worker'; State = $reconciliationWorker }
    )) {
        if ($null -ne $worker.State) {
            if (-not $workerRestartCounts.ContainsKey($worker.Name)) {
                $workerRestartCounts[$worker.Name] = $worker.State.RestartCount
            }
            elseif ($worker.State.RestartCount -gt $workerRestartCounts[$worker.Name]) {
                $workerRestartIncreased[$worker.Name] = $true
            }
        }
    }

    $requestTimeout = [Math]::Max(1, [Math]::Min(
        $script:HttpTimeoutSeconds,
        [Math]::Ceiling(($deadline - [DateTime]::UtcNow).TotalSeconds)
    ))
    $endpoint = Get-HttpResponse -Path $endpointPath -TimeoutSeconds $requestTimeout
    $queues = Get-QueueConsumers
    $dbHealthy = ($null -ne $db -and $db.Health -eq 'healthy' -and $db.Running)
    $rabbitmqHealthy = ($null -ne $rabbitmq -and $rabbitmq.Health -eq 'healthy' -and $rabbitmq.Running)
    $appHealthy = ($null -ne $app -and $app.Health -eq 'healthy' -and $app.Running)
    $notificationsHealthy = (
        $null -ne $notificationsWorker -and
        $notificationsWorker.Running -and
        -not $workerRestartIncreased.ContainsKey('notifications-worker')
    )
    $reconciliationHealthy = (
        $null -ne $reconciliationWorker -and
        $reconciliationWorker.Running -and
        -not $workerRestartIncreased.ContainsKey('reconciliation-worker')
    )
    $queuesHealthy = (
        $queues['notifications.payment_events'] -ge 1 -and
        $queues['reconciliation.requests'] -ge 1
    )
    $endpointHealthy = ($endpoint.StatusCode -eq 200)

    $notificationsRestartText = 'unknown'
    if ($null -ne $notificationsWorker) {
        $notificationsRestartText = [string]$notificationsWorker.RestartCount
    }
    $reconciliationRestartText = 'unknown'
    if ($null -ne $reconciliationWorker) {
        $reconciliationRestartText = [string]$reconciliationWorker.RestartCount
    }
    $lastDetails = (
        "db=$($null -ne $db -and $db.Health -eq 'healthy'), " +
        "rabbitmq=$($null -ne $rabbitmq -and $rabbitmq.Health -eq 'healthy'), " +
        "app=$($null -ne $app -and $app.Health -eq 'healthy'), " +
        "GET $endpointPath=$($endpoint.StatusCode), " +
        "notifications-worker=$($null -ne $notificationsWorker -and $notificationsWorker.Running) " +
        "restarts=$notificationsRestartText, " +
        "reconciliation-worker=$($null -ne $reconciliationWorker -and $reconciliationWorker.Running) " +
        "restarts=$reconciliationRestartText, " +
        "notifications.payment_events consumers=$($queues['notifications.payment_events']), " +
        "reconciliation.requests consumers=$($queues['reconciliation.requests'])"
    )

    if (
        $dbHealthy -and $rabbitmqHealthy -and $appHealthy -and
        $notificationsHealthy -and $reconciliationHealthy -and
        $queuesHealthy -and $endpointHealthy -and
        [DateTime]::UtcNow -le $deadline
    ) {
        $healthy = $true
        break
    }
    if ($SimulateFailure -and $endpoint.StatusCode -eq 404) {
        break
    }
    if ($workerRestartIncreased.Count -gt 0) {
        break
    }
    $remainingSeconds = ($deadline - [DateTime]::UtcNow).TotalSeconds
    if ($remainingSeconds -gt 0) {
        Start-Sleep -Seconds ([Math]::Min($script:PollIntervalSeconds, [Math]::Ceiling($remainingSeconds)))
    }
} while ([DateTime]::UtcNow -lt $deadline)

$openApiTimeout = [Math]::Max(1, [Math]::Min(
    $script:HttpTimeoutSeconds,
    [Math]::Max(1, [Math]::Ceiling(($deadline - [DateTime]::UtcNow).TotalSeconds))
))
$openApi = Get-HttpResponse -Path '/openapi.json' -TimeoutSeconds $openApiTimeout
$operationCount = 0
if ($openApi.StatusCode -eq 200) {
    try {
        $openApiDocument = $openApi.Content | ConvertFrom-Json
        $methods = @('get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace')
        foreach ($path in $openApiDocument.paths.PSObject.Properties) {
            foreach ($method in $path.Value.PSObject.Properties) {
                if ($methods -contains $method.Name.ToLowerInvariant()) {
                    $operationCount++
                }
            }
        }
        Write-Output "GET /openapi.json returned 200; operations: $operationCount (informational)."
    }
    catch {
        Write-Output "GET /openapi.json returned 200; operation count unavailable (informational): $($_.Exception.Message)"
    }
}
else {
    Write-Output "GET /openapi.json returned $($openApi.StatusCode); operation count unavailable (informational)."
}

$script:HealthDetails = $lastDetails
Write-Output "Health details: $lastDetails"
if ($healthy) {
    Write-Output "Health check passed within $HealthTimeoutSeconds seconds."
    exit 0
}
Write-Output "Health check failed after a maximum of $HealthTimeoutSeconds seconds."
exit 1
