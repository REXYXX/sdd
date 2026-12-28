@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto setup_error
)
"%PY%" -c "import sys;sys.exit(0 if sys.version_info >= (3,10) else 1)" || goto setup_error
"%PY%" -c "import asyncssh" >nul 2>&1
if errorlevel 1 (
    if exist wheels\ (
        "%PY%" -m pip install --disable-pip-version-check --no-input --only-binary=:all: --no-index --find-links wheels -q -r requirements.txt 1>&2
    ) else (
        "%PY%" -m pip install --disable-pip-version-check --no-input --only-binary=:all: -q -r requirements.txt 1>&2
    )
    if errorlevel 1 goto setup_error
)
"%PY%" -B -X utf8 host.py %*
set "rc=%errorlevel%"
popd
exit /b %rc%
:setup_error
echo Check Python 3.10+, venv, pip and the package for your CPU. 1>&2
popd
exit /b 2
