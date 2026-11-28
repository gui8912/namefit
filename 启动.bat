@echo off
cd /d "%~dp0"
title Ãû·ûÆäÊµ
chcp 65001 >nul
python app.py
if errorlevel 1 (
    echo.
    echo Startup failed. Install Python 3.9+ and ensure it is on PATH.
    pause
)
