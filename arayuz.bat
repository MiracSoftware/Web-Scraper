@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"

set "VPY=.venv-win\Scripts\python.exe"

if not exist "%VPY%" (
    echo Sanal ortam kuruluyor...
    py -3 -m venv .venv-win 2>nul || python -m venv .venv-win
)
if not exist "%VPY%" (
    echo Python bulunamadi. https://www.python.org/downloads/ adresinden kurun.
    pause
    exit /b 1
)

"%VPY%" -c "import requests, bs4, lxml, colorama, tldextract, openpyxl" 2>nul
if errorlevel 1 (
    echo Paketler yukleniyor...
    "%VPY%" -m pip install -r requirements.txt || (
        echo Paket kurulumu basarisiz oldu.
        pause
        exit /b 1
    )
)

"%VPY%" arayuz.py
if errorlevel 1 pause
