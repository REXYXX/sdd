@echo off
setlocal
if "%~1"=="" (
    call "%~dp0host.cmd"
) else (
    call "%~dp0host.cmd" connect %*
)
set "rc=%errorlevel%"
if "%~1"=="" pause
exit /b %rc%
