$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Resolve-Path (Join-Path $ScriptDir "..")
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$ContainerName = "padam-pg16-verify-" + [Guid]::NewGuid().ToString("N").Substring(0, 8)
$FailedStep = "init"

function Get-FreeTcpPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    return $port
}

try {
    # 1. Check Docker is installed and daemon is running
    $FailedStep = "docker_check"
    $null = Get-Command docker -ErrorAction Stop
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker info *> $null
    $dockerExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($dockerExit -ne 0) {
        Write-Host "FAIL [$FailedStep]: Docker daemon is not running. Start Docker Desktop / daemon and retry." -ForegroundColor Red
        exit 1
    }

    # 2. Start throwaway postgres:16 on a free port
    $FailedStep = "start_postgres"
    $Port = Get-FreeTcpPort
    & docker run -d --name $ContainerName `
        -e POSTGRES_USER=padam `
        -e POSTGRES_PASSWORD=padam_test_pw `
        -e POSTGRES_DB=padam_mig_test `
        -p "${Port}:5432" `
        postgres:16 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start postgres:16 container"
    }

    # Wait for Postgres readiness
    $FailedStep = "wait_postgres"
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        & docker exec $ContainerName pg_isready -U padam -d padam_mig_test *> $null
        if ($LASTEXITCODE -eq 0) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) {
        throw "Postgres container did not become ready within 30s"
    }

    $env:DATABASE_URL = "postgresql+asyncpg://padam:padam_test_pw@127.0.0.1:${Port}/padam_mig_test"
    Push-Location $BackendDir

    try {
        # 3. Upgrade to head
        $FailedStep = "alembic_upgrade_head_1"
        & $PythonExe -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head (1) failed" }

        # 4. Downgrade to the notifications revision (before first adaptive migration)
        $FailedStep = "alembic_downgrade_pre_adaptive"
        & $PythonExe -m alembic downgrade c2f4a8b1d902
        if ($LASTEXITCODE -ne 0) { throw "alembic downgrade c2f4a8b1d902 failed" }

        # 5. Upgrade back to head
        $FailedStep = "alembic_upgrade_head_2"
        & $PythonExe -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head (2) failed" }

        # 6. Run Python smoke test (insert/read 6 tables + CHECK constraint rejection)
        $FailedStep = "python_smoke_test"
        & $PythonExe -m scripts.verify_migrations_postgres_smoke
        if ($LASTEXITCODE -ne 0) { throw "Postgres smoke test failed" }
    }
    finally {
        Pop-Location
    }

    Write-Host "PASS: Postgres 16 migration upgrade/downgrade/upgrade and smoke test succeeded."
    exit 0
}
catch {
    Write-Host "FAIL [$FailedStep]: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
finally {
    if ($FailedStep -ne "docker_check") {
        & docker rm -f $ContainerName *> $null
    }
}
