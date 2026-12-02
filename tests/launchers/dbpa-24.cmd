@echo off
setlocal EnableExtensions DisableDelayedExpansion
call "%~dp0..\runner\run-suite.cmd" "%~n0" "%~1"
set "suite_exit=%errorlevel%"
echo(
pause
exit /b %suite_exit%
