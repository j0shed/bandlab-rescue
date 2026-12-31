@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
set "LOG=%~dp0bandlab-rescue-launcher.log"
> "%LOG%" echo BandLab Rescue launcher log
>> "%LOG%" echo Started: %DATE% %TIME%
>> "%LOG%" echo Folder: %CD%
>> "%LOG%" echo Detection order: python, python3, known Python313/312/311 paths, py last.
set "PY_EXE="
set "PY_ARGS="
set "PY_LABEL="
set "INSTALL_TRIED=0"

:detect_python
call :try_python "python" "" "python" "command"
if defined PY_EXE goto python_found
call :try_python "python3" "" "python3" "command"
if defined PY_EXE goto python_found
call :try_python "%LocalAppData%\Programs\Python\Python313\python.exe" "" "Python 3.13 known path" "path"
if defined PY_EXE goto python_found
call :try_python "%LocalAppData%\Programs\Python\Python312\python.exe" "" "Python 3.12 known path" "path"
if defined PY_EXE goto python_found
call :try_python "%LocalAppData%\Programs\Python\Python311\python.exe" "" "Python 3.11 known path" "path"
if defined PY_EXE goto python_found
call :try_python "py" "-3" "py -3" "command"
if defined PY_EXE goto python_found
call :try_python "py" "" "py" "command"
if defined PY_EXE goto python_found

if "%INSTALL_TRIED%"=="1" goto python_failed
set "INSTALL_TRIED=1"
echo No working Python 3.11 or newer was found.
echo Installing Python automatically with winget...
>> "%LOG%" echo No valid Python found. Trying winget install once.
where winget >nul 2>> "%LOG%"
if !errorlevel! neq 0 (
  >> "%LOG%" echo winget was not found.
  goto python_failed
)
winget install --id Python.Python.3.13 -e --silent --accept-package-agreements --accept-source-agreements >> "%LOG%" 2>&1
set "WINGET_RC=!errorlevel!"
>> "%LOG%" echo winget exit code: !WINGET_RC!
if !WINGET_RC! neq 0 goto python_failed
echo Python install finished. Checking again...
goto detect_python

:python_found
echo Using %PY_LABEL%.
>> "%LOG%" echo Selected Python: %PY_LABEL% ^("%PY_EXE%" %PY_ARGS%^)
"%PY_EXE%" %PY_ARGS% -c "import PySide6.QtWebEngineWidgets" >> "%LOG%" 2>&1
if !errorlevel! neq 0 (
  echo Installing embedded BandLab sign-in window component automatically...
  >> "%LOG%" echo PySide6 import failed. Installing PySide6 for selected Python.
  "%PY_EXE%" %PY_ARGS% -m pip install --user --upgrade PySide6 >> "%LOG%" 2>&1
  if !errorlevel! neq 0 (
    >> "%LOG%" echo pip install failed. Trying ensurepip, then pip again.
    "%PY_EXE%" %PY_ARGS% -m ensurepip --upgrade >> "%LOG%" 2>&1
    "%PY_EXE%" %PY_ARGS% -m pip install --user --upgrade PySide6 >> "%LOG%" 2>&1
  )
  "%PY_EXE%" %PY_ARGS% -c "import PySide6.QtWebEngineWidgets" >> "%LOG%" 2>&1
  if !errorlevel! neq 0 (
    echo.
    echo Embedded BandLab sign-in component install failed.
    echo BandLab Rescue will not open a browser or paste sign-in fallback.
    echo Run this launcher again to retry the install automatically.
    echo If it still fails, send this error log: %LOG%
    >> "%LOG%" echo FAILED: PySide6 embedded sign-in component unavailable after install retries.
    pause
    exit /b 1
  )
)
echo Starting BandLab Rescue...
>> "%LOG%" echo Starting: "%PY_EXE%" %PY_ARGS% -m bandlab_rescue
"%PY_EXE%" %PY_ARGS% -m bandlab_rescue >> "%LOG%" 2>&1
set "APP_RC=!errorlevel!"
>> "%LOG%" echo BandLab Rescue exit code: !APP_RC!
if !APP_RC! neq 0 (
  echo.
  echo BandLab Rescue failed to start. Exit code: !APP_RC!
  echo Error log: %LOG%
  echo Send that log file if you need help.
  pause
)
exit /b !APP_RC!

:python_failed
echo.
echo Could not find a working Python 3.11 or newer.
echo Tried: python, python3, Python313, Python312, Python311 known paths, then py.
echo Error log: %LOG%
echo Send that log file if you need help.
>> "%LOG%" echo FAILED: no valid Python candidate passed version and tkinter import validation.
pause
exit /b 1

:try_python
set "CAND_EXE=%~1"
set "CAND_ARGS=%~2"
set "CAND_LABEL=%~3"
set "CAND_KIND=%~4"
>> "%LOG%" echo Trying %CAND_LABEL%: "%CAND_EXE%" %CAND_ARGS%
if /i "%CAND_KIND%"=="path" (
  if not exist "%CAND_EXE%" (
    >> "%LOG%" echo   Not present: %CAND_EXE%
    goto :eof
  )
) else (
  where "%CAND_EXE%" >nul 2>> "%LOG%"
  if !errorlevel! neq 0 (
    >> "%LOG%" echo   Not found on PATH: %CAND_EXE%
    goto :eof
  )
)
"%CAND_EXE%" %CAND_ARGS% -c "import sys, tkinter; print('  executable:', sys.executable); print('  version:', sys.version.replace(chr(10), ' ')); raise SystemExit(0 if sys.version_info >= (3, 11) else 2)" >> "%LOG%" 2>&1
set "CAND_RC=!errorlevel!"
>> "%LOG%" echo   Validation exit code for %CAND_LABEL%: !CAND_RC!
if !CAND_RC! equ 0 (
  set "PY_EXE=%CAND_EXE%"
  set "PY_ARGS=%CAND_ARGS%"
  set "PY_LABEL=%CAND_LABEL%"
)
goto :eof
