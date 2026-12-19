param(
    [Parameter(Position = 0)]
    [ValidateSet("up", "status", "reset", "down")]
    [string]$Command = "status",
    [string]$ConfirmReset = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$ProjectLabel = "padam_demo"
$PgContainer = "padam-demo-pg16"
$QdrantContainer = "padam-demo-qdrant"
$PgVolume = "padam_demo_pgdata"
$QdrantVolume = "padam_demo_qdrant"

$PgPort = 5435
$QdrantHttpPort = 6335
$QdrantGrpcPort = 6336

$PgUser = "padam_demo"
$PgPassword = "padam_demo_local"
$PgDb = "padam_demo"
$DemoDatabaseUrl = "postgresql+asyncpg://${PgUser}:${PgPassword}@127.0.0.1:${PgPort}/${PgDb}"
$DemoQdrantUrl = "http://127.0.0.1:${QdrantHttpPort}"
$DemoQdrantCollection = "ktu_s7_knowledge"

function Assert-DockerRunning {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $null = & docker info 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    if ($code -ne 0) {
        throw "Docker daemon is not running. Start Docker Desktop and retry."
    }
}

function Assert-LocalDatabaseGuard {
    $configuredUrl = [Environment]::GetEnvironmentVariable("DATABASE_URL", "Process")
    if (-not [string]::IsNullOrWhiteSpace($configuredUrl)) {
        if ($configuredUrl -notmatch '(?i)(127\.0\.0\.1|localhost)') {
            throw "SAFETY REFUSAL: DATABASE_URL in environment is not localhost/127.0.0.1. Unset it before running demo_env.ps1."
        }
    }
}

function Get-MaskedGroqKeyHint {
    $groq = [Environment]::GetEnvironmentVariable("GROQ_API_KEY", "Process")
    if ([string]::IsNullOrWhiteSpace($groq)) {
        $dotEnvPath = Join-Path $BackendDir ".env"
        if (Test-Path $dotEnvPath) {
            foreach ($line in Get-Content $dotEnvPath) {
                if ($line -match '^\s*GROQ_API_KEY\s*=\s*(.+?)\s*$') {
                    $groq = $Matches[1].Trim('"', "'")
                    break
                }
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($groq) -or $groq -match '^(your-|PASTE_|changeme)') {
        return "<set-your-GROQ_API_KEY>"
    }
    if ($groq.Length -le 8) {
        return "****"
    }
    return "$($groq.Substring(0, 4))****$($groq.Substring($groq.Length - 4))"
}

function Ensure-Volume {
    param([string]$VolumeName)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $existing = & docker volume ls --quiet --filter "name=^${VolumeName}$" 2>&1
    $ErrorActionPreference = $prev
    if (-not ($existing -contains $VolumeName)) {
        & docker volume create --label "padam.project=$ProjectLabel" $VolumeName | Out-Null
    }
}

function Get-ContainerState {
    param([string]$Name)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $out = & docker inspect -f "{{.State.Status}}" $Name 2>$null
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    if ($code -ne 0) { return "missing" }
    return "$out".Trim()
}

function Wait-PostgresHealthy {
    for ($i = 0; $i -lt 30; $i++) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $null = & docker exec $PgContainer pg_isready -U $PgUser -d $PgDb 2>&1
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
        if ($code -eq 0) { return }
        Start-Sleep -Seconds 1
    }
    throw "Timed out waiting for $PgContainer to become healthy."
}

function Wait-QdrantHealthy {
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $resp = Invoke-RestMethod -Uri "${DemoQdrantUrl}/collections" -TimeoutSec 2
            if ($null -ne $resp) { return }
        } catch {
        }
        Start-Sleep -Seconds 1
    }
    throw "Timed out waiting for $QdrantContainer to become healthy."
}

function Invoke-DemoUp {
    Assert-DockerRunning
    Assert-LocalDatabaseGuard

    Write-Host "[demo_env] Ensuring volumes ($PgVolume, $QdrantVolume)..."
    Ensure-Volume $PgVolume
    Ensure-Volume $QdrantVolume

    $pgState = Get-ContainerState $PgContainer
    if ($pgState -eq "missing") {
        Write-Host "[demo_env] Creating Postgres 16 container ($PgContainer on 127.0.0.1:$PgPort)..."
        & docker run -d `
            --name $PgContainer `
            --label "padam.project=$ProjectLabel" `
            -e "POSTGRES_USER=$PgUser" `
            -e "POSTGRES_PASSWORD=$PgPassword" `
            -e "POSTGRES_DB=$PgDb" `
            -p "127.0.0.1:${PgPort}:5432" `
            -v "${PgVolume}:/var/lib/postgresql/data" `
            postgres:16-alpine | Out-Null
    } elseif ($pgState -ne "running") {
        Write-Host "[demo_env] Starting existing Postgres container ($PgContainer)..."
        & docker start $PgContainer | Out-Null
    } else {
        Write-Host "[demo_env] Postgres container ($PgContainer) already running."
    }

    $qState = Get-ContainerState $QdrantContainer
    if ($qState -eq "missing") {
        Write-Host "[demo_env] Creating Qdrant container ($QdrantContainer on 127.0.0.1:$QdrantHttpPort)..."
        & docker run -d `
            --name $QdrantContainer `
            --label "padam.project=$ProjectLabel" `
            -p "127.0.0.1:${QdrantHttpPort}:6333" `
            -p "127.0.0.1:${QdrantGrpcPort}:6334" `
            -v "${QdrantVolume}:/qdrant/storage" `
            qdrant/qdrant:latest | Out-Null
    } elseif ($qState -ne "running") {
        Write-Host "[demo_env] Starting existing Qdrant container ($QdrantContainer)..."
        & docker start $QdrantContainer | Out-Null
    } else {
        Write-Host "[demo_env] Qdrant container ($QdrantContainer) already running."
    }

    Write-Host "[demo_env] Waiting for services to become healthy..."
    Wait-PostgresHealthy
    Wait-QdrantHealthy
    Write-Host "[demo_env] Postgres 16 and Qdrant are healthy."

    Write-Host "[demo_env] Running 'alembic upgrade head' against $PgContainer..."
    $prevDbUrl = [Environment]::GetEnvironmentVariable("DATABASE_URL", "Process")
    try {
        [Environment]::SetEnvironmentVariable("DATABASE_URL", $DemoDatabaseUrl, "Process")
        Push-Location $BackendDir
        try {
            & $PythonExe -m alembic upgrade head
            if ($LASTEXITCODE -ne 0) {
                throw "alembic upgrade head failed with exit code $LASTEXITCODE"
            }
        } finally {
            Pop-Location
        }
    } finally {
        [Environment]::SetEnvironmentVariable("DATABASE_URL", $prevDbUrl, "Process")
    }

    $maskedGroq = Get-MaskedGroqKeyHint
    Write-Host ""
    Write-Host "[demo_env] Demo environment is UP. (backend/.env was NOT modified)"
    Write-Host "Use these environment variables in your backend shell:"
    Write-Host "  `$env:APP_ENV = 'development'"
    Write-Host "  `$env:DATABASE_URL = '$DemoDatabaseUrl'"
    Write-Host "  `$env:QDRANT_URL = '$DemoQdrantUrl'"
    Write-Host "  `$env:QDRANT_API_KEY = ''"
    Write-Host "  `$env:QDRANT_COLLECTION_NAME = '$DemoQdrantCollection'"
    Write-Host "  `$env:LLM_PROVIDER = 'groq'"
    Write-Host "  `$env:GROQ_API_KEY = '$maskedGroq'  # (replace with your key if not already set in backend/.env)"
}

function Invoke-DemoStatus {
    Assert-DockerRunning
    Write-Host "=== PADAM Demo Containers (project=$ProjectLabel) ==="
    & docker ps -a --filter "label=padam.project=$ProjectLabel" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

    $pgState = Get-ContainerState $PgContainer
    $qState = Get-ContainerState $QdrantContainer

    if ($pgState -eq "running") {
        Write-Host ""
        Write-Host "=== Alembic Head & Postgres Row Counts (127.0.0.1:$PgPort/$PgDb) ==="
        $alembicVer = & docker exec $PgContainer psql -U $PgUser -d $PgDb -t -A -c "SELECT version_num FROM alembic_version;" 2>$null
        Write-Host "Alembic version: $($alembicVer -join ', ')"
        $sql = @"
SELECT 'subjects' AS table_name, count(*) AS row_count FROM subjects
UNION ALL SELECT 'concepts', count(*) FROM concepts
UNION ALL SELECT 'document_chunks', count(*) FROM document_chunks
UNION ALL SELECT 'pyq_items', count(*) FROM pyq_items
UNION ALL SELECT 'question_bank_items', count(*) FROM question_bank_items
ORDER BY table_name;
"@
        & docker exec $PgContainer psql -U $PgUser -d $PgDb -c $sql
    } else {
        Write-Host ""
        Write-Host "Postgres ($PgContainer) is not running (state=$pgState)."
    }

    if ($qState -eq "running") {
        Write-Host "=== Qdrant Vector Counts ($DemoQdrantUrl) ==="
        try {
            $cols = Invoke-RestMethod -Uri "${DemoQdrantUrl}/collections" -TimeoutSec 3
            $colList = $cols.result.collections
            if (-not $colList -or $colList.Count -eq 0) {
                Write-Host "Collections: (none; 0 points)"
            } else {
                foreach ($col in $colList) {
                    $cName = $col.name
                    $info = Invoke-RestMethod -Uri "${DemoQdrantUrl}/collections/${cName}" -TimeoutSec 3
                    Write-Host ("Collection '{0}': points_count={1}" -f $cName, $info.result.points_count)
                }
            }
        } catch {
            Write-Host "Could not query Qdrant: $_"
        }
    } else {
        Write-Host "Qdrant ($QdrantContainer) is not running (state=$qState)."
    }
}

function Invoke-DemoReset {
    Assert-DockerRunning
    Assert-LocalDatabaseGuard

    $typed = $ConfirmReset
    if ([string]::IsNullOrWhiteSpace($typed)) {
        $typed = Read-Host "Type 'RESET DEMO' to remove padam_demo_* containers and volumes and reinitialize"
    }
    if ($typed -cne "RESET DEMO") {
        throw "Reset aborted: confirmation did not match 'RESET DEMO'."
    }

    Write-Host "[demo_env] Removing ONLY $ProjectLabel containers and volumes..."
    foreach ($c in @($PgContainer, $QdrantContainer)) {
        if ((Get-ContainerState $c) -ne "missing") {
            & docker rm -f $c | Out-Null
        }
    }
    foreach ($v in @($PgVolume, $QdrantVolume)) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $null = & docker volume rm -f $v 2>&1
        $ErrorActionPreference = $prev
    }

    Invoke-DemoUp
}

function Invoke-DemoDown {
    Assert-DockerRunning
    Write-Host "[demo_env] Stopping $ProjectLabel containers (data volumes preserved)..."
    foreach ($c in @($PgContainer, $QdrantContainer)) {
        if ((Get-ContainerState $c) -eq "running") {
            & docker stop $c | Out-Null
            Write-Host "  Stopped $c"
        } else {
            Write-Host "  $c is not running"
        }
    }
}

switch ($Command) {
    "up"     { Invoke-DemoUp }
    "status" { Invoke-DemoStatus }
    "reset"  { Invoke-DemoReset }
    "down"   { Invoke-DemoDown }
}
