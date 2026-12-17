@echo off
title VoyageMind
pushd "%~dp0"
ollama list >nul 2>&1
if errorlevel 1 start "Ollama" /min ollama serve
.venv\Scripts\python.exe -X utf8 run_local.py
if errorlevel 1 pause
popd
