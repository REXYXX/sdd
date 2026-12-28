@echo off
setlocal
pushd "%~dp0"
python -B gateway.py
popd
pause
