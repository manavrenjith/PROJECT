param(
    [switch]$Reload,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$PgContainer = "padam-demo-pg16"
$QdrantContainer = "padam-demo-qdrant"
$DemoDatabaseUrl = "postgresql+asyncpg://padam_demo:padam_demo_local@127.0.0.1:5435/padam_demo"
$DemoQdrantUrl = "http://127.0.0.1:6335"
$DemoQdrantCollection = "ktu_s7_knowledge"

# 1. Refuse if caller's DATABASE_URL points to a non-localhost host
$callerDbUrl = [Environment]::GetEnvironmentVariable("DATABASE_URL", "Process")
if (-not [string]::IsNullOrWhiteSpace($callerDbUrl)) {
    if ($callerDbUrl -notmatch '(?i)@(127\.0\.0\.1|localhost)(:|/)') {
        throw "SAFETY REFUSAL: DATABASE_URL in environment is not localhost/127.0.0.1. Refusing to start demo backend."
    }
}

# 2. Verify demo containers are up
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

$pgState = Get-ContainerState $PgContainer
$qdState = Get-ContainerState $QdrantContainer
if ($pgState -ne "running" -or $qdState -ne "running") {
    throw "Demo containers are not running ($PgContainer=$pgState, $QdrantContainer=$qdState). Run '.\backend\scripts\demo_env.ps1 up' first."
}

# 3. Export demo environment (never print secrets)
$env:APP_ENV = "development"
$env:DATABASE_URL = $DemoDatabaseUrl
$env:QDRANT_URL = $DemoQdrantUrl
$env:QDRANT_API_KEY = ""
$env:QDRANT_COLLECTION_NAME = $DemoQdrantCollection

# Read Groq / LLM provider settings from backend/.env without printing them
$dotEnvPath = Join-Path $BackendDir ".env"
if (Test-Path $dotEnvPath) {
    foreach ($line in Get-Content $dotEnvPath) {
        if ($line -match '^\s*(LLM_PROVIDER|GROQ_API_KEY|GROQ_MODEL)\s*=\s*(.+?)\s*$') {
            $k = $Matches[1]
            $v = $Matches[2].Trim('"', "'")
            if (-not [string]::IsNullOrWhiteSpace($v)) {
                [Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
}
if ([string]::IsNullOrWhiteSpace($env:LLM_PROVIDER)) {
    $env:LLM_PROVIDER = "groq"
}

# Adaptive feature flags ON; experiments OFF so every demo student sees adaptive plan
$env:ENABLE_ANSWER_EVENT_LOGGING = "true"
$env:ENABLE_ADAPTIVE_PLAN = "true"
$env:ENABLE_MASTERY_GAMIFICATION = "true"
$env:ENABLE_HINT_TUTOR = "true"
$env:ENABLE_CONCEPT_TARGETED_PRACTICE = "true"
$env:ENABLE_ADAPTIVE_EXPERIMENTS = "false"

# Final localhost check on exported DATABASE_URL
if ($env:DATABASE_URL -notmatch '(?i)@(127\.0\.0\.1|localhost)(:|/)') {
    throw "SAFETY REFUSAL: Exported DATABASE_URL host is not localhost/127.0.0.1."
}

Write-Host "TARGET: 127.0.0.1:5435/padam_demo, qdrant 127.0.0.1:6335"
Write-Host ("FLAGS: ENABLE_ANSWER_EVENT_LOGGING={0} ENABLE_ADAPTIVE_PLAN={1} ENABLE_MASTERY_GAMIFICATION={2} ENABLE_HINT_TUTOR={3} ENABLE_CONCEPT_TARGETED_PRACTICE={4} ENABLE_ADAPTIVE_EXPERIMENTS={5}" -f `
    $env:ENABLE_ANSWER_EVENT_LOGGING, `
    $env:ENABLE_ADAPTIVE_PLAN, `
    $env:ENABLE_MASTERY_GAMIFICATION, `
    $env:ENABLE_HINT_TUTOR, `
    $env:ENABLE_CONCEPT_TARGETED_PRACTICE, `
    $env:ENABLE_ADAPTIVE_EXPERIMENTS)

if ($CheckOnly) {
    exit 0
}

Set-Location $BackendDir
$uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000")
if ($Reload) {
    $uvicornArgs += "--reload"
}
& $PythonExe @uvicornArgs
