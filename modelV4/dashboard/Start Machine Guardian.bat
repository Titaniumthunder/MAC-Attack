@echo off
rem Double-click to start the Machine Guardian dashboard and open it in the browser.
rem Pick the source (live sensor or a recorded bearing) on the page and press Start.
rem Close this window to stop the dashboard.
title Machine Guardian dashboard
cd /d "%~dp0..\.."

set "PY="
for %%P in (python "py -3.12" py python3) do (
  if not defined PY (
    %%~P -c "import numpy, scipy, pandas, torch, matplotlib, sklearn" >nul 2>&1 && set "PY=%%~P"
  )
)
if not defined PY (
  echo Could not find a Python with modelV4's packages ^(numpy, scipy, pandas, torch, matplotlib, scikit-learn^).
  echo Install them with:  python -m pip install -r modelV4\base\requirements.txt
  pause
  exit /b 1
)

echo Starting Machine Guardian with %PY% ...
%PY% modelV4\dashboard\server.py --open %*
if errorlevel 1 pause
