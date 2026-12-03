@echo off
rem Windows: double-click to start the Machine Guardian dashboard and open it in the browser.
rem Pick live sensors, test data or training data on the page and press Start. Close this window to stop it.
rem (Mac: "Start Machine Guardian.command"; Linux: start_machine_guardian.sh)
title Machine Guardian dashboard
cd /d "%~dp0..\.."

set "PY="
for %%P in (python "py -3" py python3) do (
  if not defined PY (
    %%~P -c "import numpy, scipy, pandas, torch, matplotlib, sklearn" >nul 2>&1 && set "PY=%%~P"
  )
)
if not defined PY (
  echo Could not find a Python 3 with modelV4's packages ^(numpy, scipy, pandas, torch, matplotlib, scikit-learn^).
  echo Install Python 3.12 or newer from python.org, then run:
  echo     python -m pip install numpy scipy pandas matplotlib scikit-learn torch sounddevice pyserial
  pause
  exit /b 1
)

rem Sensor support (audio inputs, serial ports): installed once if missing.
%PY% -c "import sounddevice, serial" >nul 2>&1 || (
  echo Installing sensor support ^(sounddevice, pyserial^) ...
  %PY% -m pip install --quiet sounddevice pyserial
)

echo Starting Machine Guardian with %PY% ...
%PY% modelV4\dashboard\server.py --open %*
if errorlevel 1 pause
