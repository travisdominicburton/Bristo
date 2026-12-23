@echo off
title BandLab Kit Maker
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The setup hasn't been done on this computer. See README.md.
  pause
  exit /b 1
)
curl.exe -s -o nul --max-time 2 http://localhost:8100/
if not errorlevel 1 (
  echo It is already running. Opening the page.
  start "" http://localhost:8100/kits
  exit /b 0
)
echo Starting. The page opens in your browser when it is ready.
echo.
echo KEEP THIS WINDOW OPEN while you use it. Closing it stops the program.
start "" /b cmd /c "curl.exe -s -o nul --retry 60 --retry-delay 1 --retry-connrefused http://localhost:8100/ && start http://localhost:8100/kits"
".venv\Scripts\python.exe" -m uvicorn server:app --port 8100 --log-level warning --timeout-graceful-shutdown 3
echo.
echo The program has stopped. If you didn't stop it, the reason is above.
pause