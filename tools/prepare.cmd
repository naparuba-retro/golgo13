@echo off
rem RecompLauncher's setup step on Windows ("prepare" in recomplauncher.json): finds Python 3.10+ and runs prepare.py with it.
cd /d "%~dp0"
set "PY="
for %%P in ("py -3" python python3) do if not defined PY %%~P -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%~P"
if not defined PY goto nopython
%PY% prepare.py %*
exit /b %errorlevel%

:nopython
echo Missing: Python 3.10 or newer. The game is built on your PC from your own ROMs, and the build needs it.
echo Install Python from https://www.python.org/downloads/ (tick "Add python.exe to PATH"). If you don't have them yet, also install the Visual Studio Build Tools with "Desktop development with C++": https://visualstudio.microsoft.com/visual-cpp-build-tools/
echo Then press Set Up again.
exit /b 1
