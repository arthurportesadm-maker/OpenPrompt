@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Instalar OpenPrompt

set PY=py -3.12
%PY% -c "import sys;sys.exit(sys.maxsize<2**32)" >nul 2>&1
if not errorlevel 1 goto instalar
set PY=py -3.13
%PY% -c "import sys;sys.exit(sys.maxsize<2**32)" >nul 2>&1
if not errorlevel 1 goto instalar
set PY=py -3.11
%PY% -c "import sys;sys.exit(sys.maxsize<2**32)" >nul 2>&1
if not errorlevel 1 goto instalar
set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PY% goto instalar
set PY=python
%PY% -c "import sys;sys.exit(sys.maxsize<2**32 or sys.version_info[1] not in (11,12,13))" >nul 2>&1
if not errorlevel 1 goto instalar

echo O OpenPrompt precisa do Python 3.12. Vou instalar com o winget, o instalador do Windows.
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PY% goto instalar
echo.
echo Não consegui instalar o Python. Baixe o Python 3.12 em https://www.python.org/downloads/windows/
echo Na instalação, marque "Add python.exe to PATH". Depois, rode este arquivo de novo.
pause
exit /b 1

:instalar
%PY% -X utf8 instalar.py
if not errorlevel 1 exit /b 0
echo.
echo A instalação não terminou. Mande o texto desta janela para o Claude.
pause
exit /b 1
