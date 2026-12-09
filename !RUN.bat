@echo off
REM ============================================================
REM  HAMMER - Stress Test Launcher (Windows)
REM  Double-click this file to start the tool
REM ============================================================

chcp 65001 >nul
title NoMad - Stress Test Tool
color 0F

cd /d "%~dp0"

echo.
echo ================================================================
echo   HAMMER - Stress Test Launcher
echo ================================================================
echo.

REM ---- check for python ----
where python >nul 2>nul
if %errorlevel% neq 0 (
    where py >nul 2>nul
    if %errorlevel% neq 0 (
        echo [ERROR] Python not found!
        echo.
        echo Please install Python 3.9+ from: https://www.python.org/downloads/
        echo Make sure to check "Add Python to PATH" during install.
        echo.
        pause
        exit /b 1
    )
    set PY=py
) else (
    set PY=python
)

echo [OK] Python found: 
%PY% --version
echo.

REM ---- install dependencies ----
echo [..] Installing dependencies (aiohttp, rich)...
echo.
%PY% -m pip install --user --upgrade aiohttp rich
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Failed to install dependencies.
    echo Try running this as Administrator.
    pause
    exit /b 1
)
echo.
echo [OK] Dependencies installed.
echo.

REM ---- run the tool ----
echo ================================================================
echo   Starting HAMMER...
echo ================================================================
echo.
cls
%PY% _.py

echo.
echo ================================================================
echo   Test finished. Press any key to close.
echo ================================================================
pause >nul
