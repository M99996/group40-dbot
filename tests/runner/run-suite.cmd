@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "dbot_suite=%~1"
if not defined dbot_suite (
    >&2 echo A prepared D-Bot suite name is required.
    exit /b 2
)

pushd "%~dp0..\.." || exit /b 1
set "dbot_spec=tests/specs/%dbot_suite%.json"
if not exist "%dbot_spec%" (
    >&2 echo Missing D-Bot specification "%dbot_spec%".
    popd
    exit /b 2
)

set "dbot_process_review="
if /i "%~2"=="--process-review" (
    set "dbot_process_review=--process-review"
) else if "%~2"=="" (
    echo Process review sends this suite's evidence packets to the configured OpenAI API.
    "%SystemRoot%\System32\choice.exe" /C YN /N /M "Include Luna process review? [Y/N] "
    if errorlevel 3 goto review_selection_error
    if not errorlevel 1 goto review_selection_error
    if not errorlevel 2 set "dbot_process_review=--process-review"
) else if /i not "%~2"=="--diagnosis-only" (
    >&2 echo Use --process-review or --diagnosis-only.
    popd
    exit /b 2
)

rem Load the API key from the repository's .env file for this run.
set "OPENAI_API_KEY="
echo Starting D-Bot suite "%dbot_suite%".
call docker compose --env-file .env -f tests/runner/compose.yaml run --rm runner python -B tests/runner/run_test.py --spec "%dbot_spec%" %dbot_process_review%
set "dbot_exit=%errorlevel%"
if "%dbot_exit%"=="0" (
    echo D-Bot completed. Results are under "tests\results\%dbot_suite%".
) else (
    >&2 echo D-Bot exited with code %dbot_exit%. See the output above.
)
popd
exit /b %dbot_exit%

:review_selection_error
>&2 echo Process review selection did not complete.
popd
exit /b 2
