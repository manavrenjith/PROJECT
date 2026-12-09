param(
    [switch]$Keep,
    [Alias("check-env")]
    [switch]$CheckEnv,
    [string]$SubjectCode = "DEMO101",
    [string]$LogFile = "",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

if ($ExtraArgs -contains "--check-env") {
    $CheckEnv = $true
}

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$RepoRoot = (Resolve-Path (Join-Path $BackendDir "..")).Path
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$RunId = [Guid]::NewGuid().ToString("N").Substring(0, 8)
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (-not $LogFile) {
    $LogFile = Join-Path $BackendDir "local_full_smoke_${Timestamp}.log"
}
$UvicornOutLog = Join-Path $BackendDir "local_full_smoke_uvicorn_${Timestamp}.out.log"
$UvicornErrLog = Join-Path $BackendDir "local_full_smoke_uvicorn_${Timestamp}.err.log"

$PgContainer = "padam-pg16-smoke-$RunId"
$QdrantContainer = "padam-qdrant-smoke-$RunId"
$StartedPg = $false
$StartedQdrant = $false
$UvicornProc = $null
$FailedStep = "init"
$StepSummary = [System.Collections.Generic.List[string]]::new()

function Write-Log {
    param([string]$Message)
    $line = "[$(Get-Date -Format 'HH:mm:ss')] $Message"
    Write-Host $line
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

function Get-FreeTcpPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    return $port
}

function Import-DotEnvSafe {
    param([string]$EnvPath)
    if (-not (Test-Path $EnvPath)) { return 0 }
    $loadedKeys = 0
    foreach ($rawLine in Get-Content $EnvPath) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $eqIdx = $line.IndexOf("=")
        if ($eqIdx -le 0) { continue }
        $key = $line.Substring(0, $eqIdx).Trim()
        $val = $line.Substring($eqIdx + 1).Trim()
        if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
            $val = $val.Substring(1, $val.Length - 2)
        }
        $existing = [Environment]::GetEnvironmentVariable($key, "Process")
        if ([string]::IsNullOrEmpty($existing)) {
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
            $loadedKeys++
        }
    }
    return $loadedKeys
}

function Run-LoggedPython {
    param(
        [string]$StepName,
        [string[]]$PyArgs
    )
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $output = & $PythonExe @PyArgs 2>&1
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    foreach ($item in $output) {
        $txt = "$item"
        Write-Host $txt
        Add-Content -Path $LogFile -Value $txt -Encoding UTF8
        if ($txt -match '^\[(PASS|FAIL|SKIPPED)\]') {
            $StepSummary.Add($txt)
        }
    }
    if ($exitCode -ne 0) {
        throw "$StepName failed with exit code $exitCode"
    }
}

function Test-SmokeEnv {
    $provider = [Environment]::GetEnvironmentVariable("LLM_PROVIDER", "Process")
    if ([string]::IsNullOrWhiteSpace($provider)) { $provider = "groq" }
    $providerNorm = $provider.Trim().ToLowerInvariant()

    if ($providerNorm -eq "groq") {
        $groqKey = [Environment]::GetEnvironmentVariable("GROQ_API_KEY", "Process")
        $badPlaceholders = @(
            "",
            "PASTE_YOUR_GROQ_KEY_HERE",
            "your-groq-api-key",
            "changeme"
        )
        $trimmed = if ($groqKey) { $groqKey.Trim() } else { "" }
        if ([string]::IsNullOrEmpty($trimmed) -or ($badPlaceholders -contains $trimmed) -or $trimmed.StartsWith("your-") -or $trimmed.StartsWith("PASTE_")) {
            return "GROQ_API_KEY is missing, empty, or still a placeholder in backend/.env (provider=groq). Paste a real Groq key and retry."
        }
        return $null
    }
    elseif ($providerNorm -eq "gemini") {
        $gemKey = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Process")
        $trimmed = if ($gemKey) { $gemKey.Trim() } else { "" }
        if ([string]::IsNullOrWhiteSpace($trimmed) -or $trimmed.StartsWith("your-") -or $trimmed.StartsWith("PASTE_")) {
            return "GEMINI_API_KEY is missing, empty, or still a placeholder in backend/.env (provider=gemini)."
        }
        return $null
    }
    return $null
}

function Test-GroqModelAvailability {
    $groqKey = [Environment]::GetEnvironmentVariable("GROQ_API_KEY", "Process")
    $trimmedKey = if ($groqKey) { $groqKey.Trim() } else { "" }
    $groqModel = [Environment]::GetEnvironmentVariable("GROQ_MODEL", "Process")
    if ([string]::IsNullOrWhiteSpace($groqModel)) { $groqModel = "openai/gpt-oss-120b" }
    $groqModel = $groqModel.Trim()

    try {
        $resp = Invoke-RestMethod `
            -Uri "https://api.groq.com/openai/v1/models" `
            -Headers @{ Authorization = "Bearer $trimmedKey" } `
            -Method Get `
            -TimeoutSec 5 `
            -ErrorAction Stop
    }
    catch {
        $statusCode = $null
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
            $statusCode = [int]$_.Exception.Response.StatusCode
        }
        if ($statusCode -eq 401 -or $statusCode -eq 403) {
            return @{ Status = "FAIL"; Message = "GROQ_API_KEY was rejected by Groq API (HTTP $statusCode)." }
        }
        return @{ Status = "WARN"; Message = "Could not verify GROQ_MODEL '$groqModel' against Groq API (network/timeout). Continuing." }
    }

    $allIds = @()
    if ($resp -and $resp.data) {
        $allIds = @($resp.data | ForEach-Object { $_.id } | Where-Object { $_ })
    }
    if ($allIds -contains $groqModel) {
        return @{ Status = "OK"; Message = "GROQ_MODEL '$groqModel' is available" }
    }

    $chatModels = @(
        $allIds |
        Where-Object { $_ -notmatch '(?i)whisper|orpheus|guard|tts|embed' } |
        Select-Object -First 5
    )
    $availText = if ($chatModels.Count -gt 0) { $chatModels -join ", " } else { "none returned" }
    return @{
        Status = "FAIL"
        Message = "GROQ_MODEL '$groqModel' is not in your Groq account's model list. Available chat models (up to 5): $availText"
    }
}

$loadedBackendEnv = Import-DotEnvSafe (Join-Path $BackendDir ".env")
$loadedRootEnv = Import-DotEnvSafe (Join-Path $RepoRoot ".env")

if ($CheckEnv) {
    $envErr = Test-SmokeEnv
    if ($envErr) {
        Write-Host "[FAIL] check_env: $envErr"
        exit 1
    }
    $prov = ([Environment]::GetEnvironmentVariable("LLM_PROVIDER", "Process") | ForEach-Object { if ($_) { $_.Trim().ToLowerInvariant() } else { "groq" } })
    $modelNote = ""
    if ($prov -eq "groq") {
        $modelCheck = Test-GroqModelAvailability
        if ($modelCheck.Status -eq "FAIL") {
            Write-Host "[FAIL] check_env: $($modelCheck.Message)"
            exit 1
        }
        elseif ($modelCheck.Status -eq "WARN") {
            Write-Host "[WARN] check_env: $($modelCheck.Message)"
        }
        else {
            $modelNote = ", $($modelCheck.Message)"
        }
    }
    Write-Host "OK (provider=$prov, backend_env_keys_loaded=$loadedBackendEnv$modelNote)"
    exit 0
}

$preflightErr = Test-SmokeEnv
if ($preflightErr) {
    Write-Host "[FAIL] preflight: $preflightErr"
    exit 1
}

Write-Log "=== PADAM Local Full Smoke (run_id=$RunId, subject=$SubjectCode, keep=$Keep) ==="

try {
    # 0. Report loaded env key counts silently (never log values)
    $FailedStep = "load_env"
    $hasGemini = -not [string]::IsNullOrWhiteSpace($env:GEMINI_API_KEY)
    $hasGroq = -not [string]::IsNullOrWhiteSpace($env:GROQ_API_KEY)
    Write-Log "[PASS] load_env: backend_env_keys=$loadedBackendEnv root_env_keys=$loadedRootEnv gemini_key_present=$hasGemini groq_key_present=$hasGroq"
    $StepSummary.Add("[PASS] load_env: gemini_key_present=$hasGemini groq_key_present=$hasGroq")

    # 1. Check Docker daemon
    $FailedStep = "docker_check"
    $null = Get-Command docker -ErrorAction Stop
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker info *> $null
    $dockerExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($dockerExit -ne 0) {
        throw "Docker daemon is not running. Start Docker Desktop / daemon and retry."
    }
    Write-Log "[PASS] docker_check: Docker daemon reachable"
    $StepSummary.Add("[PASS] docker_check: Docker daemon reachable")

    # 2. Start throwaway postgres:16 container on a free port
    $FailedStep = "start_postgres"
    $PgPort = Get-FreeTcpPort
    & docker run -d --name $PgContainer `
        -e POSTGRES_USER=padam `
        -e POSTGRES_PASSWORD=padam_smoke_pw `
        -e POSTGRES_DB=padam_smoke `
        -p "${PgPort}:5432" `
        postgres:16 *> $null
    if ($LASTEXITCODE -ne 0) { throw "Failed to start postgres:16 container" }
    $StartedPg = $true

    $pgReady = $false
    for ($i = 0; $i -lt 30; $i++) {
        & docker exec $PgContainer pg_isready -U padam -d padam_smoke *> $null
        if ($LASTEXITCODE -eq 0) { $pgReady = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $pgReady) { throw "postgres:16 container did not become ready within 30s" }
    $env:DATABASE_URL = "postgresql+asyncpg://padam:padam_smoke_pw@127.0.0.1:${PgPort}/padam_smoke"
    Write-Log "[PASS] start_postgres: $PgContainer ready on 127.0.0.1:${PgPort}"
    $StepSummary.Add("[PASS] start_postgres: ready on port $PgPort")

    # 3. Start throwaway qdrant/qdrant container on a free port (real vector store, never faked)
    $FailedStep = "start_qdrant"
    $QdrantPort = Get-FreeTcpPort
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker run -d --name $QdrantContainer `
        -p "${QdrantPort}:6333" `
        qdrant/qdrant:latest *> $null
    $qdrantRunExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($qdrantRunExit -ne 0) {
        throw "Failed to start qdrant/qdrant:latest container. Ensure internet/DockerHub access or pre-pull 'docker pull qdrant/qdrant:latest'."
    }
    $StartedQdrant = $true

    $qdrantReady = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:${QdrantPort}/collections" -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200) { $qdrantReady = $true; break }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $qdrantReady) { throw "Qdrant container did not become ready on port $QdrantPort within 30s" }

    $env:QDRANT_URL = "http://127.0.0.1:${QdrantPort}"
    $env:QDRANT_API_KEY = ""
    $env:QDRANT_COLLECTION_NAME = "padam_smoke_docs"
    Write-Log "[PASS] start_qdrant: $QdrantContainer ready at $env:QDRANT_URL (collection=$env:QDRANT_COLLECTION_NAME)"
    $StepSummary.Add("[PASS] start_qdrant: ready on port $QdrantPort")

    # Configure dev + adaptive feature flags for ingestion, uvicorn, and smoke
    $env:APP_ENV = "development"
    if (-not $env:SECRET_KEY) { $env:SECRET_KEY = "dev-smoke-secret-key-not-for-prod" }
    $env:ENABLE_ANSWER_EVENT_LOGGING = "true"
    $env:ENABLE_ADAPTIVE_PLAN = "true"
    $env:ENABLE_MASTERY_GAMIFICATION = "true"
    $env:ENABLE_HINT_TUTOR = "true"
    $env:ENABLE_CONCEPT_TARGETED_PRACTICE = "true"
    $env:ENABLE_BANK_SERVING = "true"

    Push-Location $BackendDir
    try {
        # 4. Run alembic upgrade head
        $FailedStep = "alembic_upgrade"
        Run-LoggedPython -StepName "alembic_upgrade" -PyArgs @("-m", "alembic", "upgrade", "head")
        Write-Log "[PASS] alembic_upgrade: schema upgraded to head"
        $StepSummary.Add("[PASS] alembic_upgrade: schema at head")

        # 5. Seed demo student + DEMO101 synthetic PYQ weights
        $FailedStep = "seed_demo_student"
        Run-LoggedPython -StepName "seed_demo_student" -PyArgs @("-m", "scripts.seed_demo_student", "--i-know-this-is-dev", "--count", "1", "--subject-code", $SubjectCode)
        $StepSummary.Add("[PASS] seed_demo_student: seeded $SubjectCode + demo_student_1")

        # 6. Ingest synthetic DEMO101 notes through DocumentProcessor (chunking + embedding + Qdrant + BM25)
        $FailedStep = "ingest_demo_notes"
        Run-LoggedPython -StepName "ingest_demo_notes" -PyArgs @("-m", "scripts.ingest_demo_notes", "--i-know-this-is-dev", "--subject-code", $SubjectCode)

        # 7. Start uvicorn on a free port
        $FailedStep = "start_uvicorn"
        $ApiPort = Get-FreeTcpPort
        $UvicornProc = Start-Process -FilePath $PythonExe `
            -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$ApiPort") `
            -WorkingDirectory $BackendDir `
            -RedirectStandardOutput $UvicornOutLog `
            -RedirectStandardError $UvicornErrLog `
            -PassThru

        $apiReady = $false
        for ($i = 0; $i -lt 45; $i++) {
            if ($UvicornProc.HasExited) {
                throw "uvicorn exited early with code $($UvicornProc.ExitCode). Check $UvicornErrLog"
            }
            try {
                $hResp = Invoke-WebRequest -Uri "http://127.0.0.1:${ApiPort}/api/v1/health" -UseBasicParsing -TimeoutSec 2
                if ($hResp.StatusCode -eq 200) { $apiReady = $true; break }
            } catch {
                Start-Sleep -Seconds 1
            }
        }
        if (-not $apiReady) {
            throw "uvicorn did not become healthy on 127.0.0.1:${ApiPort} within 45s"
        }
        Write-Log "[PASS] start_uvicorn: listening on http://127.0.0.1:${ApiPort} (pid=$($UvicornProc.Id))"
        $StepSummary.Add("[PASS] start_uvicorn: listening on port $ApiPort")

        # 8. Run e2e_smoke.py --with-llm
        $FailedStep = "e2e_smoke"
        Run-LoggedPython -StepName "e2e_smoke" -PyArgs @(
            "-m", "scripts.e2e_smoke",
            "--base-url", "http://127.0.0.1:${ApiPort}",
            "--subject-code", $SubjectCode,
            "--with-llm",
            "--uvicorn-log", $UvicornOutLog
        )
    }
    finally {
        Pop-Location
    }

    Write-Log ""
    Write-Log "=== ONE-SCREEN SUMMARY ==="
    foreach ($s in $StepSummary) {
        Write-Host "  $s"
        Add-Content -Path $LogFile -Value "  $s" -Encoding UTF8
    }
    Write-Log "Log file: $LogFile"
    exit 0
}
catch {
    Write-Log "[FAIL] ${FailedStep}: $($_.Exception.Message)"
    Write-Log "=== ONE-SCREEN SUMMARY (FAILED AT $FailedStep) ==="
    foreach ($s in $StepSummary) {
        Write-Host "  $s"
        Add-Content -Path $LogFile -Value "  $s" -Encoding UTF8
    }
    Write-Log "Log file: $LogFile"
    exit 1
}
finally {
    if ($UvicornProc -and -not $UvicornProc.HasExited) {
        Stop-Process -Id $UvicornProc.Id -Force -ErrorAction SilentlyContinue
        Write-Log "Stopped uvicorn (pid=$($UvicornProc.Id))"
    }
    if (-not $Keep) {
        if ($StartedPg) { & docker rm -f $PgContainer *> $null }
        if ($StartedQdrant) { & docker rm -f $QdrantContainer *> $null }
    } else {
        Write-Log "Keeping containers (--Keep): postgres=$PgContainer qdrant=$QdrantContainer"
    }
}
