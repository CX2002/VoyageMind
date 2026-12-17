@echo off
title VoyageMind
pushd "%~dp0"
.venv\Scripts\python.exe -X utf8 setup_local.py --interactive
pause
popd
