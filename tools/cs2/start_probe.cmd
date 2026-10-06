@echo off
setlocal
cd /d "%~dp0\..\.."
where py >nul 2>nul
if errorlevel 1 (
  set "AGENTOB_PYTHON=python"
) else (
  set "AGENTOB_PYTHON=py -3"
)
%AGENTOB_PYTHON% --version
if errorlevel 1 (
  echo Install Python 3.11 or newer, then retry.
  pause
  exit /b 1
)
set "AGENTOB_RUN=data\derived\cs2-phase2-runs\run-%RANDOM%-%RANDOM%"
echo Run directory: %AGENTOB_RUN%
echo Open http://127.0.0.1:8799 after the receiver starts.
%AGENTOB_PYTHON% tools\cs2\phase2_probe.py --out "%AGENTOB_RUN%\gsi.jsonl" --cfg "%AGENTOB_RUN%\gamestate_integration_agentob.cfg"
pause
