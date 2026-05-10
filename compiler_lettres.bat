@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "PYTHON_EXE=%SCRIPT_DIR%.venv\Scripts\python.exe"
set "SCRIPT_PATH=%SCRIPT_DIR%compile_latex.py"

if exist "%PYTHON_EXE%" (
    "%PYTHON_EXE%" "%SCRIPT_PATH%"
) else (
    python "%SCRIPT_PATH%"
)

exit /b %errorlevel%