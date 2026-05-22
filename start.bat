@echo off
setlocal EnableDelayedExpansion
title Software Architect Agent - Launcher

echo.
echo  ================================================
echo   Multi-Agent Software Architect Assistant
echo  ================================================
echo.

:: ── Check .env ────────────────────────────────────
if not exist ".env" (
    if exist ".env.example" (
        echo [INFO] .env not found. Copying from .env.example...
        copy ".env.example" ".env" >nul
        echo [WARN] Edit .env and add your API keys, then re-run start.bat
        pause
        exit /b 1
    ) else (
        echo [ERROR] Neither .env nor .env.example found. Cannot continue.
        pause
        exit /b 1
    )
)
echo [OK] .env found.

:: ── Ensure uv is available ────────────────────────
where uv >nul 2>&1
if %errorlevel% neq 0 (
    echo [INFO] uv not found. Installing via pip...
    pip install uv --quiet
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to install uv. Make sure Python/pip is in PATH.
        pause
        exit /b 1
    )
    echo [OK] uv installed.
    :: Refresh PATH so the newly installed uv is visible
    for /f "delims=" %%i in ('python -c "import sysconfig; print(sysconfig.get_path(\"scripts\"))"') do set "PY_SCRIPTS=%%i"
    set "PATH=%PY_SCRIPTS%;%PATH%"
)
echo [OK] uv is available.

:: ── Install agent dependencies via uv ─────────────
echo [INFO] Syncing agent dependencies (uv)...
uv sync --no-install-project --quiet
if %errorlevel% neq 0 (
    echo [ERROR] uv sync failed.
    pause
    exit /b 1
)
echo [OK] Agent dependencies ready.

:: ── Bootstrap gateway venv if missing ─────────────
if not exist "llm_gatewayV3\.venv" (
    echo [INFO] Creating gateway virtual environment...
    python -m venv "llm_gatewayV3\.venv"
    echo [INFO] Installing gateway dependencies...
    "llm_gatewayV3\.venv\Scripts\pip" install -q -r "llm_gatewayV3\requirements.txt"
    echo [OK] Gateway dependencies installed.
) else (
    echo [OK] Gateway venv exists.
)

:: ── Start LLM Gateway V3 in a separate window ─────
echo [INFO] Starting LLM Gateway V3 on port 8101...
set "GATEWAY_DIR=%~dp0llm_gatewayV3"
start "LLM Gateway V3" /d "%GATEWAY_DIR%" cmd /k gateway_start.bat

:: ── Wait for gateway to be reachable ──────────────
echo [INFO] Waiting for gateway to be ready...
set /a attempts=0
:wait_loop
set /a attempts+=1
if %attempts% gtr 30 (
    echo [WARN] Gateway did not respond after 60s. It may still be starting.
    goto ready
)
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri http://localhost:8101/docs -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop; exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel% equ 0 goto gateway_ready
timeout /t 2 /nobreak >nul
goto wait_loop

:gateway_ready
echo [OK] Gateway is ready.

:ready
echo.
echo  ================================================
echo   System is UP. Run your query:
echo.
echo   uv run python agent6.py "Design a REST API for user auth"
echo   uv run python agent6.py "Design microservices for e-commerce"
echo   uv run python agent6.py "Your query" --no-mcp
echo.
echo   NOTE: If uv was just installed, open a new terminal first.
echo  ================================================
echo.
