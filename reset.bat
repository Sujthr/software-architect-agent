@echo off
setlocal
title Software Architect Agent - Reset

echo.
echo  ================================================
echo   Reset: Clearing state, exports, and logs
echo  ================================================
echo.

:: ── Clear memory ──────────────────────────────────
if exist "state\memory.json" (
    del /f /q "state\memory.json"
    echo [OK] state\memory.json deleted.
) else (
    echo [INFO] state\memory.json already empty.
)

:: ── Clear exports ─────────────────────────────────
if exist "exports\*.md" (
    del /f /q "exports\*.md"
    echo [OK] exports\ cleared.
) else (
    echo [INFO] exports\ already empty.
)

:: ── Clear logs ────────────────────────────────────
if exist "logs\*.log" (
    del /f /q "logs\*.log"
    echo [OK] logs\ cleared.
) else (
    echo [INFO] logs\ already empty.
)

:: ── Clear gateway call DB ─────────────────────────
if exist "llm_gatewayV3\gateway_v3.db" (
    del /f /q "llm_gatewayV3\gateway_v3.db"
    echo [OK] gateway_v3.db cleared.
) else (
    echo [INFO] gateway_v3.db already empty.
)

echo.
echo  ================================================
echo   Clean slate. Ready for a fresh assignment run.
echo  ================================================
echo.
