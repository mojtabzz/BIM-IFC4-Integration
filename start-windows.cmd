@echo off
rem Building-as-Code on Windows: sets everything up the first time, then starts the app.
rem   start-windows.cmd            set up if needed, start, open the browser
rem   start-windows.cmd --setup    set up only
setlocal
cd /d "%~dp0"

rem The structural solver (openseespywin) is built for Python 3.12 only.
set "PY="
if exist ".venv\Scripts\python.exe" goto venv
py -3.12 -c "import sys" >nul 2>nul && set "PY=py -3.12"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set PY="%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%ProgramFiles%\Python312\python.exe" set PY="%ProgramFiles%\Python312\python.exe"
if not defined PY python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.12 was not found. Install it, open a new window and run this again:
  echo   winget install -e --id Python.Python.3.12
  goto fail
)
echo Creating the Python environment...
%PY% -m venv .venv || goto fail

:venv
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))"
if errorlevel 1 (
  echo The .venv folder uses another Python version. Delete the .venv folder and run this again.
  goto fail
)
echo Checking the Python packages...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -e engine -e api || goto fail

if exist "web\dist\index.html" if not "%~1"=="--setup" goto run
set "NPM="
where npm.cmd >nul 2>nul && set "NPM=npm.cmd"
if not defined NPM if exist "%ProgramFiles%\nodejs\npm.cmd" (
  set "PATH=%ProgramFiles%\nodejs;%PATH%"
  set "NPM=npm.cmd"
)
if not defined NPM (
  echo Node.js was not found. Install it, open a new window and run this again:
  echo   winget install -e --id OpenJS.NodeJS.LTS
  goto fail
)
echo Building the web app...
pushd web
call npm.cmd ci || (popd & goto fail)
call npm.cmd run build || (popd & goto fail)
popd

:run
if "%~1"=="--setup" exit /b 0
if not defined OSM_CONTACT echo Tip: set OSM_CONTACT to your email address; OpenStreetMap asks for a contact.
echo.
echo Building-as-Code is starting on http://127.0.0.1:8000  (keep this window open, Ctrl+C stops it)
start "" /min cmd /c "timeout /t 6 /nobreak >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn bac_api.main:app --host 127.0.0.1 --port 8000
exit /b %errorlevel%

:fail
echo.
echo Setup stopped.
if not defined CI pause
exit /b 1
