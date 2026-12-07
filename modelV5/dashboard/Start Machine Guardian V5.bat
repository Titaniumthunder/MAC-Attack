@echo off
rem Windows: double-click to start the Machine Guardian V5 dashboard and open it in the browser.
rem Pick live sensors or a recording on the page and press Start. Close this window to stop it.
rem Recordings: those on this computer. Without them: "Start Machine Guardian V5 (no data needed).bat".
rem (Mac: "Start Machine Guardian V5.command")
title Machine Guardian V5 dashboard
cd /d "%~dp0..\.."

set "PY="
for %%P in (python "py -3" py python3) do (
  if not defined PY (
    %%~P -c "import numpy, scipy, pandas, torch, matplotlib, sklearn" >nul 2>&1 && set "PY=%%~P"
  )
)
if not defined PY (
  for %%P in (python "py -3" py python3) do (
    if not defined PY ( %%~P -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1 && set "PY=%%~P" )
  )
  if not defined PY (
    echo Python 3.12 or newer is not installed. Get it from python.org, then double-click this again.
    pause
    exit /b 1
  )
  call :install || exit /b 1
)

rem Sensor support (audio inputs, serial ports): installed once if missing.
%PY% -c "import sounddevice, serial" >nul 2>&1 || (
  echo Installing sensor support ^(sounddevice, pyserial^) ...
  %PY% -m pip install --quiet sounddevice pyserial
)

echo Starting Machine Guardian with %PY% ...
%PY% modelV5\dashboard\server.py --open %*
if errorlevel 1 pause
exit /b

:install
echo modelV5's Python packages are missing (numpy, scipy, pandas, torch, matplotlib, scikit-learn).
choice /M "Install them now (about 1 GB, once)"
if errorlevel 2 exit /b 1
%PY% -m pip install numpy scipy pandas matplotlib scikit-learn torch sounddevice pyserial || (pause & exit /b 1)
exit /b 0
