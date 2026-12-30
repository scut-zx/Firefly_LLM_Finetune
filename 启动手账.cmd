@echo off
setlocal
cd /d "%~dp0"
echo Open http://localhost:8765/ in your browser. Press Ctrl+C to stop.
python -m firefly --offline
if errorlevel 1 (
  echo If port 8765 is already in use, open http://localhost:8765/ or run python -m firefly --offline --port 8770
  pause
)
endlocal
