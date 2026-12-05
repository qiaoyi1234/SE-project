@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "LAB_PY=..\.venv\Scripts\python.exe"
if exist "%LAB_PY%" goto run
set "LAB_PY=.venv\Scripts\python.exe"
if exist "%LAB_PY%" goto run
python -m venv .venv
if errorlevel 1 goto fail
"%LAB_PY%" -m pip install -r project\requirements-lock.txt
if errorlevel 1 goto fail
:run
"%LAB_PY%" test\run_lab.py --stage all
if errorlevel 1 goto fail
echo All local experiment checks completed.
pause
exit /b 0
:fail
echo Experiment failed. See the console and test\records for details.
pause
exit /b 1
