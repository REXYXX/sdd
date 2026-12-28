@echo off
setlocal
pushd "%~dp0"
python -B host.py
popd
pause
