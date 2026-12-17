@echo off
cd /d "%~dp0"
set "PY=C:\msys64\ucrt64\bin\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" tools\preview_dialogue.py --play
if errorlevel 1 pause
