@echo off
setlocal EnableExtensions DisableDelayedExpansion

set "workbench_arguments=--require-browser"
if "%~1"=="" goto no_arguments
if not "%~2"=="" goto command_options
if not "%2"=="" goto command_options
if "%~1"=="--init" set "workbench_arguments=--init"
if "%~1"=="--configure-text" set "workbench_arguments=--configure-text"
if "%~1"=="--setup" set "workbench_arguments=--setup --require-browser"
if "%~1"=="--setup-local-model" set "workbench_arguments=--setup-local-model --require-browser"
if "%~1"=="--setup-local-asr" set "workbench_arguments=--setup-local-asr --require-browser"
if "%~1"=="--setup-local" set "workbench_arguments=--setup-local-model --setup-local-asr --require-browser"
if "%~1"=="--disable-local-asr" set "workbench_arguments=--disable-local-asr --require-browser"
if "%~1"=="--select-local-model" set "workbench_arguments=--select-local-model --require-browser"
if "%~1"=="--use-hosted" set "workbench_arguments=--use-hosted --require-browser"
if "%~1"=="--demo" set "workbench_arguments=--demo --require-browser"
if "%~1"=="--stop-demo" set "workbench_arguments=--stop-demo"
if "%~1"=="--check" set "workbench_arguments=--check"
if "%~1"=="--diagnose" set "workbench_arguments=--diagnose"
if "%~1"=="--check-text" set "workbench_arguments=--check-text"
if "%workbench_arguments%"=="--require-browser" goto command_options
goto prerequisites

:no_arguments
if not "%1"=="" goto command_options

:prerequisites
if not exist "%~dp0scripts\start-workbench.py" goto incomplete
if not exist "%~dp0infra\compose.workbench.yml" goto incomplete
if not exist "%~dp0infra\.env.workbench.example" goto incomplete

rem Select an installed runtime without invoking Python's on-demand installer.
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "PYLAUNCHER_DRYRUN="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
for %%I in (py.exe) do set "workbench_py=%%~$PATH:I"
if not defined workbench_py goto direct_python
rem An explicit tag ignores older defaults in PY_PYTHON3 or py.ini.
set "workbench_python_selector=-V:3"
"%workbench_py%" %workbench_python_selector% -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto launch_py
rem Older launchers may support only the original short selector.
set "workbench_python_selector=-3"
"%workbench_py%" %workbench_python_selector% -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 goto direct_python

:launch_py
"%workbench_py%" %workbench_python_selector% -I -X utf8 "%~dp0scripts\start-workbench.py" %workbench_arguments%
set "workbench_result=%errorlevel%"
goto done

:direct_python
for %%I in (python.exe) do set "workbench_python=%%~$PATH:I"
if not defined workbench_python goto missing_python
if /i "%workbench_python%"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" goto missing_python
"%workbench_python%" -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 goto missing_python
"%workbench_python%" -I -X utf8 "%~dp0scripts\start-workbench.py" %workbench_arguments%
set "workbench_result=%errorlevel%"
goto done

:incomplete
echo Extract the entire LiveCut Workbench ZIP, then open Start-Workbench.cmd in the extracted folder. 1>&2
set "workbench_result=1"
goto done

:missing_python
echo LiveCut needs Python 3.11 or newer available as py.exe or python.exe on PATH. 1>&2
set "workbench_result=1"
goto done

:command_options
echo Use scripts\start-workbench.py for command-line options. 1>&2
exit /b 2

:done
if not "%workbench_arguments%"=="--require-browser" exit /b %workbench_result%
if "%workbench_result%"=="0" exit /b 0
pause
exit /b %workbench_result%
