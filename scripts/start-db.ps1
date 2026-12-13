# Windows first start. Never replace an existing project container or volume.
param([switch]$ResumeEmptyVolume)

$ErrorActionPreference = 'Stop'
$originalPort = $env:EKS_DB_PORT
$originalContext = $env:DOCKER_CONTEXT
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $python = '.\.venv\Scripts\python.exe'
    if ($env:DOCKER_HOST -or $env:DOCKER_TLS_VERIFY) { throw 'Unexpected Docker host override.' }
    $context = docker context show
    if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve Docker context.' }
    $endpoint = docker context inspect $context --format '{{.Endpoints.docker.Host}}'
    if ($LASTEXITCODE -ne 0 -or $endpoint -notin 'npipe:////./pipe/dockerDesktopLinuxEngine','npipe:////./pipe/docker_engine') {
        throw 'A local Docker Desktop named pipe is required.'
    }
    $env:DOCKER_CONTEXT = $context
    $ports = & $python -c "from eks.settings import Settings; s=Settings(); print(s.db_port); print(s.api_port)"
    if ($LASTEXITCODE -ne 0) { throw 'Check project settings and the Python environment.' }
    $env:EKS_DB_PORT = [int]$ports[0]
    $apiPort = [int]$ports[1]
    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if (($listeners.Port -contains [int]$env:EKS_DB_PORT) -or ($listeners.Port -contains $apiPort)) {
        throw 'A project port is busy. Check the existing listener or change .env before starting.'
    }

    $dockerBytes = docker info --format '{{.MemTotal}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect Docker.' }
    docker ps --format '{{.Names}} {{.Status}} {{.Ports}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect running containers.' }
    $usage = docker stats --no-stream --format '{{.MemUsage}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect Docker memory.' }
    $used = 0
    foreach ($line in $usage) {
        if ($line -notmatch '^([\d.]+)(B|KiB|MiB|GiB) /') { throw 'Unknown memory units.' }
        $used += [double]::Parse($Matches[1], [cultureinfo]::InvariantCulture) * @{
            B = 1; KiB = 1KB; MiB = 1MB; GiB = 1GB
        }[$Matches[2]]
    }
    $hostFree = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory * 1KB
    $dockerFree = [long]$dockerBytes - $used
    Write-Output ('Host available {0:N2} GiB, Docker limit minus container usage {1:N2} GiB' -f ($hostFree / 1GB), ($dockerFree / 1GB))
    if ($hostFree -lt (2GB + 512MB) -or $dockerFree -lt (1GB + 512MB)) {
        throw 'Insufficient headroom for the database and project reserves. No container started.'
    }
    if ((Get-PSDrive -Name (Get-Location).Drive.Name).Free -lt 31GB) {
        throw 'Insufficient space for the disk reserve and initial database.'
    }
    $existing = docker ps -a --filter 'label=com.docker.compose.project=eks-foundation' --format '{{.Names}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot verify project containers.' }
    $volume = docker volume ls --filter 'name=^eks-foundation_pgdata$' --format '{{.Name}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot verify volumes.' }
    $network = docker network ls --filter 'name=^eks-foundation_database$' --format '{{.Name}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot verify networks.' }
    if ($existing -or $network) {
        throw 'Existing project container or network found. Refusing first startup.'
    }
    if ([bool]$volume -ne [bool]$ResumeEmptyVolume) {
        throw 'Only use -ResumeEmptyVolume to inspect a leftover volume after interrupted creation.'
    }
    $routes = Get-NetRoute -AddressFamily IPv4 | Select-Object -ExpandProperty DestinationPrefix
    if (-not $routes) { throw 'Cannot verify host routes.' }
    $guardArgs = @()
    if ($ResumeEmptyVolume) { $guardArgs += '--resume-empty-volume' }
    $routes | & $python -m tools.db_preflight @guardArgs
    if ($LASTEXITCODE -ne 0) { throw 'Project subnet or storage verification failed.' }
    $hostFree = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory * 1KB
    Write-Output ('Windows available immediately before Compose {0:N3} GiB' -f ($hostFree / 1GB))
    if ($hostFree -lt (2GB + 512MB)) {
        throw 'Insufficient Windows memory after verification.'
    }
    docker compose -p eks-foundation -f compose.yaml up -d --no-recreate --wait --wait-timeout 120 postgres
    if ($LASTEXITCODE -ne 0) { throw 'Database startup failed. Inspect the project without removing data.' }
}
finally {
    $env:DOCKER_CONTEXT = $originalContext
    $env:EKS_DB_PORT = $originalPort
    Pop-Location
}
