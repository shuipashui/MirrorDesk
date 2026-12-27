@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || (
    echo Cannot open the MirrorDesk project folder.
    pause
    exit /b 1
)
if not exist "app.py" goto missing_files
if not exist "tools\scrcpy\scrcpy-win64-v4.1\scrcpy.exe" goto missing_files
if not exist "tools\scrcpy\scrcpy-win64-v4.1\adb.exe" goto missing_files

rem Test the interpreter itself. Windows may expose a Store alias as python.exe.
set "PROBE=import sys, tkinter; sys.exit(sys.version_info < (3, 10))"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "%PROBE%" >nul 2>&1 && goto run_venv
)
py -3 -c "%PROBE%" >nul 2>&1 && goto run_py
python -c "%PROBE%" >nul 2>&1 && goto run_python
echo MirrorDesk needs Python 3.10 or newer with Tkinter.
echo Create .venv in this folder using a working Python installation.
goto failed

:run_venv
".venv\Scripts\python.exe" "app.py"
goto finished

:run_py
py -3 "app.py"
goto finished

:run_python
python "app.py"

:finished
if errorlevel 1 goto failed
popd
exit /b 0

:missing_files
echo MirrorDesk files are missing. Check app.py and the tools folder.

:failed
pause
popd
exit /b 1
