param([switch]$NoBrowser)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$frontend = Join-Path $root "frontend"
$backend = Join-Path $root "backend"
$started = [System.Collections.Generic.List[object]]::new()
$logFolder = Join-Path $env:TEMP ("Twiggy-Genie\run-" + [DateTime]::UtcNow.ToString("yyyyMMdd-HHmmss") + "-" + $PID)
New-Item -ItemType Directory -Path $logFolder -Force | Out-Null

function Test-Port([int]$Port) {
    return [bool](Test-NetConnection -ComputerName "127.0.0.1" -Port $Port -WarningAction SilentlyContinue -InformationLevel Quiet)
}

function Test-Http([string]$Uri) {
    try {
        $response = Invoke-WebRequest -Uri $Uri -TimeoutSec 2 -UseBasicParsing
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 300
    } catch { return $false }
}

function Stop-OwnedProcess([object]$Entry) {
    $process = Get-Process -Id $Entry.Process.Id -ErrorAction SilentlyContinue
    if (-not $process) { return }
    $taskkill = Get-Command "taskkill.exe" -ErrorAction SilentlyContinue
    if ($taskkill) { & $taskkill.Source /PID $Entry.Process.Id /T /F *> $null }
    else { Stop-Process -Id $Entry.Process.Id -Force -ErrorAction SilentlyContinue }
}

try {
    Push-Location $root
    $nodeCommand = Get-Command "node.exe" -ErrorAction Stop
    $nodeVersionText = (& $nodeCommand.Source --version).Trim().TrimStart("v")
    $nodeVersion = [version]$nodeVersionText
    $nodeSupported = (($nodeVersion.Major -eq 22 -and $nodeVersion -ge [version]"22.13.0") -or $nodeVersion.Major -ge 24)
    if (-not $nodeSupported) { throw "Node $nodeVersionText is outside the approved range (^22.13.0 or >=24.0.0)." }
    Write-Host "Node runtime: v$nodeVersionText (supported)."

    if (-not (Test-Path -LiteralPath (Join-Path $frontend "package-lock.json"))) { throw "frontend/package-lock.json is missing. Restore the approved lockfile before starting Genie." }
    if (-not (Test-Path -LiteralPath (Join-Path $frontend "node_modules\next\dist\bin\next"))) { throw "Frontend dependencies are not installed. From frontend/, run npm ci." }

    $python = Join-Path $root ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $python)) { throw "The root virtual environment interpreter is missing at .venv\Scripts\python.exe." }

    Push-Location $backend
    try {
        $settingsProbe = @'
try:
    from app.core.settings import get_settings
    from sqlalchemy.engine import make_url
    database_name = make_url(get_settings().database_url).database
    if not database_name:
        raise ValueError("database name is missing")
    print("DATABASE_NAME=" + database_name)
except Exception as error:
    validation_errors = getattr(error, "errors", None)
    if callable(validation_errors):
        for item in validation_errors(include_input=False):
            field = ".".join(str(part) for part in item.get("loc", ("settings",)))
            issue = str(item.get("type", "validation_error"))
            print("SETTINGS_ERROR={}:{}".format(field, issue))
    else:
        print("SETTINGS_ERROR=loading:{}".format(type(error).__name__))
    raise SystemExit(2)
'@
        $settingsOutput = (& $python -c $settingsProbe 2>$null | Out-String).Trim()
        $settingsExit = $LASTEXITCODE
    } finally { Pop-Location }
    if ($settingsExit -ne 0) {
        $safeSettingsErrors = @($settingsOutput -split "`r?`n" | Where-Object { $_ -match '^SETTINGS_ERROR=[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+$' })
        if ($safeSettingsErrors.Count -gt 0) { $details = $safeSettingsErrors -join "; " }
        else { $details = "settings probe failed without a safe diagnostic" }
        throw "Validated application settings could not provide DATABASE_URL ($details). Settings load from process environment and the private root .env at $root\.env. Set DATABASE_URL privately there or in the launching process; no connection string or credentials are displayed. No services were started."
    }
    if ($settingsOutput -notmatch '^DATABASE_NAME=([A-Za-z0-9_.-]+)$') {
        throw "Validated application settings did not return a safe database name. No services were started."
    }
    $configuredDatabase = $Matches[1]
    if ($configuredDatabase -cne "twiggy_manual_qa") {
        throw "Configured database '$configuredDatabase' is not allowed. Genie launch requires twiggy_manual_qa. Update only DATABASE_URL's database target in the private root .env (D:\Twiggy-Genie\.env); a process-level DATABASE_URL takes precedence. The launcher will not switch databases."
    }
    Write-Host "Configured database target verified: twiggy_manual_qa."

    if ([string]::IsNullOrWhiteSpace($env:GROQ_API_KEY)) {
        Write-Warning "GROQ_API_KEY is missing from this PowerShell session. Set your Groq Free key privately in the launching session, then rerun run-genie.ps1."
    }

    if (-not (Test-Port 5433)) {
        $docker = Get-Command "docker.exe" -ErrorAction SilentlyContinue
        if (-not $docker) { throw "PostgreSQL is not reachable at 127.0.0.1:5433 and Docker CLI is unavailable. Start the existing Compose db service." }
        Write-Host "Starting the existing Compose db service (no migration or seed is run)…"
        & $docker.Source compose up -d --wait db *> $null
        if ($LASTEXITCODE -ne 0) { throw "Docker Compose could not start the db service. Check Docker Desktop and the local Compose configuration." }
        $deadline = [DateTime]::UtcNow.AddSeconds(45)
        while (-not (Test-Port 5433) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Seconds 1 }
        if (-not (Test-Port 5433)) { throw "PostgreSQL did not become reachable at 127.0.0.1:5433." }
    } else { Write-Host "PostgreSQL is reachable at 127.0.0.1:5433." }

    Push-Location $backend
    $currentText = (& $python -m alembic -c alembic.ini current 2>$null | Out-String)
    $currentExit = $LASTEXITCODE
    $headText = (& $python -m alembic -c alembic.ini heads 2>$null | Out-String)
    $headExit = $LASTEXITCODE
    Pop-Location
    $regexOptions = [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
    $currentIds = [regex]::Matches($currentText, "(?<![0-9a-f])[0-9a-f]{12,40}(?![0-9a-f])", $regexOptions) | ForEach-Object { $_.Value.ToLowerInvariant() }
    $headIds = [regex]::Matches($headText, "(?<![0-9a-f])[0-9a-f]{12,40}(?![0-9a-f])", $regexOptions) | ForEach-Object { $_.Value.ToLowerInvariant() }
    $expectedRevision = "6a7b8c9d0e12"
    if ($currentExit -ne 0 -or $headExit -ne 0 -or $headIds.Count -ne 1 -or $currentIds.Count -ne 1 -or $headIds[0] -ne $expectedRevision -or $currentIds[0] -ne $expectedRevision) {
        throw "The connected schema is unavailable or is not at expected Alembic revision $expectedRevision. The launcher will not migrate or change database data. Review it separately before starting the API."
    }
    Write-Host ("Database schema is at Alembic head {0}." -f $headIds[0])

    $backendUrl = "http://127.0.0.1:8000"
    if (-not (Test-Http "$backendUrl/health")) {
        if (Test-Port 8000) { throw "Port 8000 is occupied by a service that did not pass the API health check. It was left untouched." }
        $backendProcess = Start-Process -FilePath $python -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") -WorkingDirectory $backend -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logFolder "api.stdout.log") -RedirectStandardError (Join-Path $logFolder "api.stderr.log")
        $started.Add([pscustomobject]@{ Name = "FastAPI"; Process = $backendProcess })
        Write-Host "Started FastAPI (PID $($backendProcess.Id))."
    } else { Write-Host "Using the existing healthy FastAPI service." }

    $frontendUrl = "http://127.0.0.1:3000"
    if (-not (Test-Http $frontendUrl)) {
        if (Test-Port 3000) { throw "Port 3000 is occupied by a service that did not pass the frontend readiness check. It was left untouched." }
        $commandShell = (Get-Command "cmd.exe" -ErrorAction Stop).Source
        $hadGroqModel = Test-Path Env:GROQ_MODEL
        $previousGroqModel = $env:GROQ_MODEL
        $hadGroqBaseUrl = Test-Path Env:GROQ_BASE_URL
        $previousGroqBaseUrl = $env:GROQ_BASE_URL
        $env:GROQ_MODEL = "openai/gpt-oss-120b"
        $env:GROQ_BASE_URL = "https://api.groq.com/openai/v1"
        try {
            $frontendProcess = Start-Process -FilePath $commandShell -ArgumentList @("/d", "/s", "/c", "npm.cmd run dev -- --hostname 127.0.0.1 --port 3000") -WorkingDirectory $frontend -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logFolder "frontend.stdout.log") -RedirectStandardError (Join-Path $logFolder "frontend.stderr.log")
        } finally {
            if ($hadGroqModel) { $env:GROQ_MODEL = $previousGroqModel }
            else { Remove-Item Env:GROQ_MODEL -ErrorAction SilentlyContinue }
            if ($hadGroqBaseUrl) { $env:GROQ_BASE_URL = $previousGroqBaseUrl }
            else { Remove-Item Env:GROQ_BASE_URL -ErrorAction SilentlyContinue }
        }
        $started.Add([pscustomobject]@{ Name = "Next.js"; Process = $frontendProcess })
        Write-Host "Started Next.js (PID $($frontendProcess.Id))."
    } else { Write-Host "Using the existing ready Next.js service." }

    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    while ([DateTime]::UtcNow -lt $deadline -and ((-not (Test-Http "$backendUrl/health")) -or (-not (Test-Http "$frontendUrl/api/genie/status")))) {
        foreach ($entry in $started) {
            if ($entry.Process.HasExited) { throw "$($entry.Name) exited during startup. Check its log in $logFolder." }
        }
        Start-Sleep -Seconds 1
    }
    if (-not (Test-Http "$backendUrl/health")) { throw "FastAPI did not pass its /health check. No database changes were attempted by the launcher." }
    if (-not (Test-Http "$frontendUrl/api/genie/status")) { throw "Next.js did not pass its readiness check. Check the logs in $logFolder." }

    $provider = Invoke-RestMethod -Uri "$frontendUrl/api/genie/status" -TimeoutSec 5
    if (-not $provider.configurationValid) { throw "The active frontend does not report the approved Groq model and endpoint. Stop that frontend manually and rerun the launcher." }
    if ($provider.providerConfigured) { Write-Host "GroqCloud provider is configured (model: openai/gpt-oss-120b; reasoning: medium)." }
    else { Write-Host "GROQ_API_KEY is not configured; Genie will show a setup message. No paid provider fallback is configured." }
    Write-Host "Genie: $frontendUrl"
    Write-Host "Commerce API: $backendUrl"
    Write-Host "MCP: $backendUrl/mcp"
    Write-Host "Press Ctrl+C to stop only the FastAPI and Next.js processes started by this script. PostgreSQL is left running with its existing volume. Logs are in $logFolder."
    if (-not $NoBrowser) { Start-Process $frontendUrl }

    while ($true) {
        Start-Sleep -Seconds 2
        foreach ($entry in $started) {
            if ($entry.Process.HasExited) { throw "$($entry.Name) stopped. Check its log in $logFolder." }
        }
    }
} catch {
    Write-Error $_.Exception.Message
    exit 1
} finally {
    if (Get-Location | Where-Object { $_.Path -ne $root }) { while ((Get-Location).Path -ne $root) { Pop-Location } }
    foreach ($entry in $started) { Stop-OwnedProcess $entry }
}
