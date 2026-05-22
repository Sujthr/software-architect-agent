@echo off
setlocal
title Software Architect Agent - Shutdown

echo.
echo  ================================================
echo   Stopping Software Architect Agent Services
echo  ================================================
echo.

:: ── Kill gateway window by title ──────────────────
echo [INFO] Stopping LLM Gateway V3...
taskkill /FI "WINDOWTITLE eq LLM Gateway V3" /F >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] Gateway window closed.
) else (
    echo [INFO] Gateway window not found. Trying port-based kill...
)

:: ── Kill any process holding port 8101 ───────────
for /f "tokens=5" %%p in ('netstat -ano 2^>nul ^| findstr ":8101 "') do (
    if not "%%p"=="0" (
        echo [INFO] Killing PID %%p on port 8101...
        taskkill /PID %%p /F >nul 2>&1
    )
)

:: ── Kill any running agent processes ─────────────
echo [INFO] Stopping any running agent6.py processes...
wmic process where "CommandLine like '%%agent6.py%%'" delete >nul 2>&1
wmic process where "CommandLine like '%%mcp_server.py%%'" delete >nul 2>&1

:: ── Confirm port 8101 is free ─────────────────────
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri http://localhost:8101/docs -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop; Write-Host '[WARN] Port 8101 still responding - manual kill may be needed.' } catch { Write-Host '[OK] Port 8101 is free.' }"

echo.
echo  ================================================
echo   All services stopped.
echo  ================================================
echo.
