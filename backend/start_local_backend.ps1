<#
.SYNOPSIS
    Start MediSlot backend for local development using the disposable PostgreSQL database.

.DESCRIPTION
    This script:
    1. Checks if the disposable PostgreSQL cluster is running on port 5433.
    2. Starts it only if it is stopped.
    3. Sets local-only environment variables for the current PowerShell process.
    4. Starts Uvicorn on 127.0.0.1:8000.
    5. Never prints passwords, connection URLs, or secrets.
    6. NEVER starts, stops, or modifies the Neon database.

.NOTES
    Prerequisites:
    - PostgreSQL 18 installed at default location (C:\Program Files\PostgreSQL\18\bin\)
    - Disposable cluster data directory at .\.pg18_disposable\
    - Python virtual environment at .\venv\ with dependencies installed
    - PGTEST_PASS environment variable set (or provide via prompt)

    The disposable database:
    - Host: localhost:5433
    - Database: medislot_integration_test
    - User: postgres
    - Password: PGTEST_PASS (set in environment, not in .env files)
    - Migration state: 008_doctor_credentials_verification (head)

.EXAMPLE
    # Set password once per session (not stored in script)
    $env:PGTEST_PASS = 'medislot_test_local'
    .\start_local_backend.ps1

.EXAMPLE
    # Or let the script prompt for it
    .\start_local_backend.ps1
#>

param(
    [Parameter(Mandatory=$false)]
    [string]$PostgresDataDir = ".\.pg18_disposable",

    [Parameter(Mandatory=$false)]
    [int]$PostgresPort = 5433,

    [Parameter(Mandatory=$false)]
    [string]$PostgresBinPath = "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe",

    [Parameter(Mandatory=$false)]
    [string]$PythonVenv = ".\venv\Scripts\python.exe",

    [Parameter(Mandatory=$false)]
    [string]$ServerHost = "127.0.0.1",

    [Parameter(Mandatory=$false)]
    [int]$ServerPort = 8000
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-Status {
    param([string]$Message)
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $Message" -ForegroundColor Cyan
}

function Write-Success {
    param([string]$Message)
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $Message" -ForegroundColor Green
}

function Write-WarningMsg {
    param([string]$Message)
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] WARNING: $Message" -ForegroundColor Yellow
}

function Write-ErrorMsg {
    param([string]$Message)
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] ERROR: $Message" -ForegroundColor Red
}

# ---------------------------------------------------------------------------
# 1. Check/obtain PGTEST_PASS
# ---------------------------------------------------------------------------
if (-not $env:PGTEST_PASS) {
    Write-WarningMsg "PGTEST_PASS not set in environment."
    $pass = Read-Host -Prompt "Enter disposable PostgreSQL password (PGTEST_PASS)" -AsSecureString
    $env:PGTEST_PASS = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($pass)
    )
    if (-not $env:PGTEST_PASS) {
        Write-ErrorMsg "PGTEST_PASS is required. Aborting."
        exit 1
    }
    Write-Status "PGTEST_PASS set for this session."
}

# ---------------------------------------------------------------------------
# 2. Check/obtain SECRET_KEY
# ---------------------------------------------------------------------------
if (-not $env:SECRET_KEY) {
    Write-WarningMsg "SECRET_KEY not set in environment."
    Write-Status "Generating a temporary SECRET_KEY for local development..."
    # Generate a 64-char hex key (32 bytes)
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:SECRET_KEY = -join ($bytes | ForEach-Object { $_.ToString("x2") })
    Write-Success "SECRET_KEY generated for this session."
}

# ---------------------------------------------------------------------------
# 3. Verify PostgreSQL binaries exist
# ---------------------------------------------------------------------------
if (-not (Test-Path $PostgresBinPath)) {
    Write-ErrorMsg "PostgreSQL pg_ctl.exe not found at: $PostgresBinPath"
    Write-Status "Expected location: C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe"
    Write-Status "Install PostgreSQL 18 or update \$PostgresBinPath parameter."
    exit 1
}

# ---------------------------------------------------------------------------
# 4. Check if disposable PostgreSQL is already running on port 5433
# ---------------------------------------------------------------------------
function Test-PostgresRunning {
    param([int]$Port = 5433)
    $listeners = netstat -ano | Select-String ":$Port\s"
    return $listeners -match "LISTENING"
}

Write-Status "Checking disposable PostgreSQL on port $PostgresPort..."

if (Test-PostgresRunning -Port $PostgresPort) {
    Write-Success "Disposable PostgreSQL is already running on port $PostgresPort."
} else {
    Write-Status "Disposable PostgreSQL not running. Starting..."

    # Check if data directory exists
    if (-not (Test-Path $PostgresDataDir)) {
        Write-ErrorMsg "Disposable data directory not found: $PostgresDataDir"
        exit 1
    }

    # Remove stale postmaster.pid if present
    $pidFile = Join-Path $PostgresDataDir "postmaster.pid"
    if (Test-Path $pidFile) {
        Write-WarningMsg "Removing stale postmaster.pid..."
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }

    # Start PostgreSQL
    $startArgs = @(
        "start"
        "-D", $PostgresDataDir
        "-o", "-p $PostgresPort"
        "-l", (Join-Path $PostgresDataDir "logfile")
        "-w"  # wait for startup
    )

    Write-Status "Starting PostgreSQL: pg_ctl.exe $($startArgs -join ' ')"
    $result = & $PostgresBinPath @startArgs

    if ($LASTEXITCODE -ne 0) {
        Write-ErrorMsg "Failed to start disposable PostgreSQL. Exit code: $LASTEXITCODE"
        Write-Status "Check log: $PostgresDataDir\logfile"
        exit 1
    }

    # Verify it's actually listening
    Start-Sleep -Seconds 2
    if (Test-PostgresRunning -Port $PostgresPort) {
        Write-Success "Disposable PostgreSQL started successfully on port $PostgresPort."
    } else {
        Write-ErrorMsg "PostgreSQL process started but not listening on port $PostgresPort."
        exit 1
    }
}

# ---------------------------------------------------------------------------
# 5. Verify Python virtual environment
# ---------------------------------------------------------------------------
if (-not (Test-Path $PythonVenv)) {
    Write-ErrorMsg "Python virtual environment not found at: $PythonVenv"
    Write-Status "Run: python -m venv venv && .\venv\Scripts\activate && pip install -r requirements.txt"
    exit 1
}

# ---------------------------------------------------------------------------
# 6. Set local-only environment variables (process scope only)
# ---------------------------------------------------------------------------
Write-Status "Setting local development environment variables..."

$env:DATABASE_URL = "postgresql+asyncpg://postgres:$($env:PGTEST_PASS)@localhost:$PostgresPort/medislot_integration_test"
$env:MIGRATION_DATABASE_URL = "postgresql+asyncpg://postgres:$($env:PGTEST_PASS)@localhost:$PostgresPort/medislot_integration_test"
$env:ENVIRONMENT = "development"
$env:DEBUG = "true"
$env:HOST = $ServerHost
$env:PORT = $ServerPort
$env:PGDATABASE = "medislot_integration_test"
$env:TEST_DATABASE_MODE = "local"
$env:PGTEST_DISPOSABLE_CONFIRM = "YES"

# Cookie settings for local development
$env:COOKIE_SECURE = "false"
$env:SESSION_COOKIE_NAME = "session_token"
$env:CSRF_COOKIE_NAME = "csrf_token"
$env:CSRF_HEADER_NAME = "X-CSRF-Token"
$env:CORS_ORIGINS = '["http://localhost:5173","http://127.0.0.1:5173"]'
$env:FRONTEND_URL = "http://127.0.0.1:5173"
$env:COOKIE_DOMAIN = "127.0.0.1"
$env:LOG_LEVEL = "INFO"
$env:LOG_FORMAT = "json"

Write-Success "Environment variables set (process scope only)."

# ---------------------------------------------------------------------------
# 7. Display startup summary (no secrets)
# ---------------------------------------------------------------------------
Write-Status "========================================"
Write-Status "  MediSlot Local Backend Starting"
Write-Status "========================================"
Write-Status "Database:     localhost:$PostgresPort/medislot_integration_test (DISPOSABLE)"
Write-Status "API Server:   http://${ServerHost}:${ServerPort}"
Write-Status "API Docs:     http://${ServerHost}:${ServerPort}/docs"
Write-Status "Environment:  development (local)"
Write-Status "Secrets:      PGTEST_PASS, SECRET_KEY (from environment)"
Write-Status "========================================"

# ---------------------------------------------------------------------------
# 8. Start Uvicorn
# ---------------------------------------------------------------------------
Write-Status "Starting Uvicorn on ${ServerHost}:${ServerPort}..."
Write-Status "Press Ctrl+C to stop."

try {
    & $PythonVenv -m uvicorn app.main:app `
        --host $ServerHost `
        --port $ServerPort `
        --reload
}
catch {
    Write-ErrorMsg "Uvicorn failed: $_"
    exit 1
}