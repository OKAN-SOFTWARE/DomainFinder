@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto try_python
py -3 -c "import tkinter" >nul 2>&1
if errorlevel 1 goto try_python
py -3 "%~dp0DomainFinder.py"
if errorlevel 1 pause
exit /b
:try_python
where python >nul 2>&1
if errorlevel 1 goto missing
python -c "import tkinter" >nul 2>&1
if errorlevel 1 goto missing
python "%~dp0DomainFinder.py"
if errorlevel 1 pause
exit /b
:missing
echo Python 3 with Tkinter is required. Install Python from https://www.python.org/downloads/windows/ and enable Tcl/Tk and PATH.
pause
exit /b 1
