@echo off
title Copy keys for GitHub
cd /d "%~dp0"
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
  py -3 github_keys.py
  goto done
)
for /d %%P in ("%LocalAppData%\Programs\Python\Python3*") do (
  if exist "%%P\python.exe" (
    "%%P\python.exe" github_keys.py
    goto done
  )
)
python -c "import sys" >nul 2>nul
if not errorlevel 1 (
  python github_keys.py
  goto done
)
echo Python is not installed. Get it free from https://www.python.org/downloads/ and open this file again.
:done
pause
