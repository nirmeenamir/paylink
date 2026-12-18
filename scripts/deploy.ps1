[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]{11,127}$')]
    [string]$Sha,
    [switch]$SimulateFailure,
    [switch]$DryRun,
    [int]$HealthTimeoutSeconds = 0,
    [string]$DeployHome = $(if ([string]::IsNullOrWhiteSpace($env:PAYLINK_DEPLOY_HOME)) {
        Join-Path $env:USERPROFILE '.paylink-deploy'
    }
    else {
        $env:PAYLINK_DEPLOY_HOME
    }),
    [string]$ProjectName = 'paylink'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:DefaultHealthTimeoutSeconds = 180
$script:ImageRetentionCount = 3
$script:ReleaseImages = @(
    'paylink-app',
    'paylink-notifications-worker',
    'paylink-reconciliation-worker',
    'paylink-electroco-mock',
    'paylink-aquaco-mock',
    'paylink-topupnet-mock',
    'paylink-sms-mock'
)
$script:Result = 'FAILED'
$script:PreviousShaSummary = 'none'
$script:RunningTags = 'unavailable'
$script:HealthDetails = 'Not run.'
$script:FailureMessage = ''
$script:PlanRecorded = $false
$script:DeploymentStarted = $false

if ($HealthTimeoutSeconds -eq 0) {
    $HealthTimeoutSeconds = $script:DefaultHealthTimeoutSeconds
}
if ($HealthTimeoutSeconds -lt 1) {
    throw 'HealthTimeoutSeconds must be a positive number of seconds.'
}

function Write-History {
    param(
        [Parameter(Mandatory = $true)][string]$ReleaseSha,
        [Parameter(Mandatory = $true)][string]$Action
    )

    $timestamp = [DateTime]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
    $line = "$timestamp $ReleaseSha $Action$([Environment]::NewLine)"
    [System.IO.File]::AppendAllText(
        (Join-Path $DeployHome 'history.log'),
        $line,
        (New-Object System.Text.UTF8Encoding($false))
    )
}

function Invoke-DockerCommand {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments,
        [switch]$AllowFailure
    )

    Write-Host ">> docker $($Arguments -join ' ')"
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
        Write-Host ([string]$line)
    }
    if ($exitCode -ne 0 -and -not $AllowFailure) {
        throw "docker $($Arguments -join ' ') failed with exit code $exitCode."
    }
    return [pscustomobject]@{
        ExitCode = $exitCode
        Output   = $output
    }
}

function Assert-RepositoryRoot {
    $expectedRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\')
    $currentRoot = [System.IO.Path]::GetFullPath((Get-Location).Path).TrimEnd('\')
    if (-not [string]::Equals($expectedRoot, $currentRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Run deploy.ps1 from the repository root. Current directory: $currentRoot"
    }
    if (-not (Test-Path (Join-Path $currentRoot 'docker-compose.yml'))) {
        throw "docker-compose.yml was not found in repository root: $currentRoot"
    }
}

function Get-LastGoodSha {
    $path = Join-Path $DeployHome 'last-good-sha.txt'
    if (-not (Test-Path $path)) {
        return ''
    }
    return ([System.IO.File]::ReadAllText($path)).Trim()
}

function Set-ReleaseTag {
    param([Parameter(Mandatory = $true)][string]$ReleaseSha)

    $env:IMAGE_TAG = $ReleaseSha.Substring(0, 12)
    Write-Output "IMAGE_TAG=$env:IMAGE_TAG"
}

function Invoke-HealthCheck {
    param([switch]$Simulate)

    $healthScript = Join-Path $PSScriptRoot 'healthcheck.ps1'
    $arguments = @(
        '-NoLogo',
        '-NoProfile',
        '-ExecutionPolicy',
        'Bypass',
        '-File',
        $healthScript,
        '-HealthTimeoutSeconds',
        [string]$HealthTimeoutSeconds,
        '-ProjectName',
        $ProjectName
    )
    if ($Simulate) {
        $arguments += '-SimulateFailure'
    }
    $output = @(& powershell.exe @arguments 2>&1)
    $exitCode = $LASTEXITCODE
    foreach ($line in $output) {
        Write-Host ([string]$line)
    }
    $detailLine = @($output | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ -like 'Health details:*' } | Select-Object -Last 1)
    if ($detailLine.Count -gt 0) {
        $script:HealthDetails = $detailLine[0] -replace '^Health details:\s*', ''
    }
    else {
        $script:HealthDetails = 'Health check did not report final details.'
    }
    return ($exitCode -eq 0)
}

function Get-RunningImageTags {
    $result = Invoke-DockerCommand -Arguments @('compose', 'ps', '--format', 'json') -AllowFailure
    if ($result.ExitCode -ne 0) {
        return 'unavailable'
    }
    $text = (@($result.Output | ForEach-Object { [string]$_ }) -join [Environment]::NewLine).Trim()
    if ([string]::IsNullOrWhiteSpace($text)) {
        return 'none'
    }
    $records = @()
    if ($text.StartsWith('[')) {
        $records = @(ConvertFrom-Json -InputObject $text)
    }
    else {
        foreach ($line in ($text -split '\r?\n')) {
            if (-not [string]::IsNullOrWhiteSpace($line)) {
                $records += (ConvertFrom-Json -InputObject $line)
            }
        }
    }
    $tags = @()
    foreach ($record in $records) {
        if ($record.Image) {
            $tags += "$($record.Service)=$($record.Image)"
        }
    }
    if ($tags.Count -eq 0) {
        return 'none'
    }
    return ($tags -join ', ')
}

function Remove-OldReleaseTags {
    param(
        [Parameter(Mandatory = $true)][string]$CurrentReleaseTag,
        [string]$LastGoodReleaseTag = ''
    )

    $runningTags = Get-RunningImageTags
    $runningImages = @{}
    if ($runningTags -ne 'none' -and $runningTags -ne 'unavailable') {
        foreach ($entry in ($runningTags -split ', ')) {
            $parts = $entry -split '=', 2
            if ($parts.Count -eq 2) {
                $runningImages[$parts[1]] = $true
            }
        }
    }

    foreach ($repository in $script:ReleaseImages) {
        $result = Invoke-DockerCommand -Arguments @(
            'image', 'ls', '--format', '{{.Repository}}|{{.Tag}}|{{.CreatedAt}}', $repository
        ) -AllowFailure
        if ($result.ExitCode -ne 0) {
            throw "Could not list release tags for $repository."
        }
        $entries = @()
        foreach ($line in $result.Output) {
            $parts = ([string]$line) -split '\|', 3
            if ($parts.Count -eq 3 -and $parts[0] -eq $repository -and $parts[1] -ne '<none>') {
                $entries += [pscustomobject]@{
                    Repository = $parts[0]
                    Tag        = $parts[1]
                    CreatedAt  = $parts[2]
                }
            }
        }
        $releaseTags = @($entries | Where-Object { $_.Tag -ne 'latest' } | Sort-Object -Property CreatedAt -Descending)
        $keepTags = @{}
        foreach ($entry in ($releaseTags | Select-Object -First $script:ImageRetentionCount)) {
            $keepTags[$entry.Tag] = $true
        }
        if ($CurrentReleaseTag) {
            $keepTags[$CurrentReleaseTag] = $true
        }
        if ($LastGoodReleaseTag) {
            $keepTags[$LastGoodReleaseTag] = $true
        }

        foreach ($entry in $releaseTags) {
            $imageReference = "$repository`:$($entry.Tag)"
            if ($keepTags.ContainsKey($entry.Tag)) {
                continue
            }
            if ($runningImages.ContainsKey($imageReference)) {
                Write-Output "Keeping in-use image tag $imageReference."
                continue
            }
            Invoke-DockerCommand -Arguments @('image', 'rm', $imageReference) | Out-Null
        }
    }
}

function Write-DeploymentSummary {
    $simulationLine = ''
    if ($SimulateFailure) {
        $simulationLine = '- SIMULATED FAILURE (demo only)' + [Environment]::NewLine
    }
    $summary = @(
        '## PayLink deployment',
        '',
        "- SHA: $Sha",
        "- Result: $script:Result",
        "- Previous SHA: $script:PreviousShaSummary",
        "- Running image tags: $script:RunningTags",
        "- Health details: $script:HealthDetails",
        $simulationLine
    ) -join [Environment]::NewLine
    Write-Output $summary
    $summaryPath = [Environment]::GetEnvironmentVariable('GITHUB_STEP_SUMMARY')
    if (-not [string]::IsNullOrWhiteSpace($summaryPath)) {
        [System.IO.File]::AppendAllText(
            $summaryPath,
            $summary + [Environment]::NewLine,
            (New-Object System.Text.UTF8Encoding($false))
        )
    }
}

function Write-DryRunCommands {
    Write-Output 'DRY RUN: no Docker commands will be executed.'
    Write-Output 'docker compose version'
    Write-Output 'docker compose build'
    Write-Output 'docker compose up -d --remove-orphans --no-build'
    Write-Output 'docker compose ps -q <service>'
    Write-Output "docker inspect --format '{{.State.Health.Status}}|{{.State.Running}}|{{.RestartCount}}' <container-id>"
    Write-Output 'docker compose exec -T rabbitmq rabbitmqctl list_queues name consumers'
    Write-Output 'GET http://localhost:8000/health'
    Write-Output 'GET http://localhost:8000/openapi.json'
    Write-Output 'docker compose ps --format json'
    Write-Output 'docker image ls --format {{.Repository}}|{{.Tag}}|{{.CreatedAt}} <image>'
    Write-Output 'docker image rm <old-unused-release-tag>'
    Write-Output 'On a failed first deploy: docker compose down --remove-orphans'
    Write-Output 'On a failed later deploy: docker compose up -d --remove-orphans --no-build'
    $script:Result = 'DRY RUN'
}

$previousSha = ''
try {
    Assert-RepositoryRoot
    if ($DryRun) {
        Write-DryRunCommands
        $script:PreviousShaSummary = 'not read in dry run'
        $script:RunningTags = 'not inspected in dry run'
        $script:HealthDetails = 'Not run in dry run.'
        $script:Result = 'DRY RUN'
        exit 0
    }

    if (-not (Test-Path $DeployHome)) {
        New-Item -ItemType Directory -Path $DeployHome -Force | Out-Null
    }
    $env:COMPOSE_PROJECT_NAME = $ProjectName
    $composeVersion = Invoke-DockerCommand -Arguments @('compose', 'version')
    if ($composeVersion.ExitCode -ne 0) {
        throw 'Docker Compose is not available.'
    }
    if (-not (Test-Path '.env')) {
        if (-not (Test-Path '.env.example')) {
            throw '.env is missing and .env.example could not be found.'
        }
        Copy-Item -Path '.env.example' -Destination '.env'
        Write-Output 'Created .env from .env.example; an existing .env is never overwritten.'
    }

    $previousSha = Get-LastGoodSha
    if ($previousSha) {
        $script:PreviousShaSummary = $previousSha
    }
    else {
        $script:PreviousShaSummary = 'none (first deploy)'
    }
    Write-History -ReleaseSha $Sha -Action 'PLANNED'
    $script:PlanRecorded = $true

    Set-ReleaseTag -ReleaseSha $Sha
    $script:DeploymentStarted = $true
    Invoke-DockerCommand -Arguments @('compose', 'build') | Out-Null
    Invoke-DockerCommand -Arguments @('compose', 'up', '-d', '--remove-orphans', '--no-build') | Out-Null

    $healthPassed = Invoke-HealthCheck -Simulate:$SimulateFailure
    if (-not $healthPassed) {
        throw "Health check failed for release tag $env:IMAGE_TAG."
    }

    $currentTag = $Sha.Substring(0, 12)
    $previousTag = ''
    if ($previousSha -and $previousSha.Length -ge 12) {
        $previousTag = $previousSha.Substring(0, 12)
    }
    Remove-OldReleaseTags -CurrentReleaseTag $currentTag -LastGoodReleaseTag $previousTag

    [System.IO.File]::WriteAllText(
        (Join-Path $DeployHome 'last-good-sha.txt'),
        "$Sha$([Environment]::NewLine)",
        [System.Text.Encoding]::ASCII
    )
    Write-History -ReleaseSha $Sha -Action 'SUCCESS'
    $script:Result = 'SUCCESS'
    $script:RunningTags = Get-RunningImageTags
    $script:DeploymentStarted = $false
    Write-Output "Deployment succeeded for $Sha."
    Write-Output "Running image tags: $script:RunningTags"
    $exitCode = 0
}
catch {
    $script:FailureMessage = $_.Exception.Message
    Write-Output "Deployment error: $script:FailureMessage"
    if ($script:PlanRecorded) {
        Write-History -ReleaseSha $Sha -Action 'FAILED'
    }
    $exitCode = 1
    if ($script:DeploymentStarted) {
        if ($previousSha) {
            try {
                Write-Output "ROLLBACK: restoring last-good release $previousSha."
                Set-ReleaseTag -ReleaseSha $previousSha
                Invoke-DockerCommand -Arguments @('compose', 'up', '-d', '--remove-orphans', '--no-build') | Out-Null
                $rollbackHealthy = Invoke-HealthCheck
                if (-not $rollbackHealthy) {
                    throw "Health check failed for rollback release $previousSha."
                }
                Write-History -ReleaseSha $previousSha -Action "ROLLED BACK to $previousSha"
                $script:Result = "ROLLED BACK to $previousSha (deployment failed)"
                $script:RunningTags = Get-RunningImageTags
                Write-Output "Stack ended healthy on rollback release $previousSha."
                Write-Output "Running image tags: $script:RunningTags"
            }
            catch {
                $rollbackError = $_.Exception.Message
                Write-History -ReleaseSha $Sha -Action 'ROLLBACK FAILED'
                $script:Result = "ROLLBACK FAILED; stack state requires attention ($rollbackError)"
                $rollbackStatus = Invoke-DockerCommand -Arguments @('compose', 'ps') -AllowFailure
                Write-Output 'ROLLBACK FAILED. Current Compose state:'
                foreach ($line in $rollbackStatus.Output) {
                    Write-Output ([string]$line)
                }
            }
        }
        else {
            $stopResult = Invoke-DockerCommand -Arguments @('compose', 'down', '--remove-orphans') -AllowFailure
            if ($stopResult.ExitCode -eq 0) {
                Write-History -ReleaseSha $Sha -Action 'FAILED; first deploy stopped without removing volumes'
                $script:Result = 'FAILED; first deploy stack stopped, volumes retained'
                $script:RunningTags = 'none; stack stopped and volumes retained'
                Write-Output 'First deploy failed; Compose was stopped without removing volumes.'
            }
            else {
                Write-History -ReleaseSha $Sha -Action 'FAILED; first deploy cleanup failed'
                $script:Result = 'FAILED; first deploy cleanup failed, volumes retained'
                $script:RunningTags = 'unknown; Compose down failed'
            }
        }
    }
    else {
        $script:Result = "FAILED before stack change: $script:FailureMessage"
    }
}
finally {
    if ($SimulateFailure) {
        Write-Output 'SIMULATED FAILURE (demo only)'
    }
    Write-DeploymentSummary
}

exit $exitCode
