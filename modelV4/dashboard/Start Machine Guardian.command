#!/bin/bash
# macOS: double-click to start the Machine Guardian dashboard and open it in the browser.
# Pick live sensors, test data or training data on the page and press Start. Close this window (or Ctrl-C) to stop it.
# If macOS says it cannot be opened: right-click it > Open, once. The first live-sensor run asks to let Terminal use
# the microphone (the audio interface counts as one): allow it.
# Linux: start_machine_guardian.sh does the same.
cd "$(dirname "$0")/../.." || exit 1

PY=""
for p in python3 python3.13 python3.12 python; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c "import numpy, scipy, pandas, torch, matplotlib, sklearn" >/dev/null 2>&1; then
    PY="$p"; break
  fi
done
if [ -z "$PY" ]; then
  BASE=""
  for p in python3 python; do command -v "$p" >/dev/null 2>&1 && BASE="$p" && break; done
  if [ -z "$BASE" ]; then
    echo "Python 3 is not installed. Install Python 3.12 or newer from python.org, then double-click this again."
    read -r -p "Press Enter to close." _; exit 1
  fi
  echo "modelV4's Python packages are missing (numpy, scipy, pandas, torch, matplotlib, scikit-learn)."
  read -r -p "Install them now for $BASE (about 1 GB, once)? [Y/n] " ans
  case "$ans" in [nN]*) exit 1 ;; esac
  "$BASE" -m pip install --user numpy scipy pandas matplotlib scikit-learn torch sounddevice pyserial || {
    read -r -p "The install failed (see above). Press Enter to close." _; exit 1; }
  PY="$BASE"
fi

# Sensor support (audio inputs, serial ports): installed once if missing.
"$PY" -c "import sounddevice, serial" >/dev/null 2>&1 || {
  echo "Installing sensor support (sounddevice, pyserial) ..."
  "$PY" -m pip install --user --quiet sounddevice pyserial
}

echo "Starting Machine Guardian with $PY ..."
"$PY" modelV4/dashboard/server.py --open "$@" || read -r -p "Press Enter to close." _
