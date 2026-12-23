@echo off
title Social media dashboard
cd /d "%~dp0"
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
  py -3 app.py
  goto done
)
for /d %%P in ("%LocalAppData%\Programs\Python\Python3*") do (
  if exist "%%P\python.exe" (
    "%%P\python.exe" app.py
    goto done
  )
)
python -c "import sys" >nul 2>nul
if not errorlevel 1 (
  python app.py
  goto done
)
echo Python is not installed. Get it free from https://www.python.org/downloads/ and open this file again.
:done
pause
