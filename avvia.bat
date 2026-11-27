@echo off
setlocal
cd /d "%~dp0"
set HF_HOME=%~dp0.cache
title Clipper locale
set PY=
py -3 --version >nul 2>nul && set PY=py -3
if not defined PY python --version >nul 2>nul && set PY=python
if not defined PY (
  echo Python non trovato: provo a installarlo con winget...
  winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements
  echo.
  echo Installazione completata. Chiudi questa finestra e fai di nuovo doppio clic su avvia.bat
  pause
  exit /b
)
if not exist ".venv\Scripts\python.exe" (
  echo Prima installazione: creo l'ambiente e scarico le dipendenze ^(pochi minuti, solo la prima volta^)...
  %PY% -m venv .venv || goto err
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto err
)
".venv\Scripts\python.exe" server.py
if errorlevel 1 pause
exit /b
:err
echo.
echo ERRORE durante l'installazione. Controlla la connessione e rilancia avvia.bat
if exist ".venv" rmdir /s /q ".venv"
pause
