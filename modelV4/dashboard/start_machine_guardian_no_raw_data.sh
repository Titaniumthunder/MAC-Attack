#!/bin/bash
# Linux: the dashboard for a computer WITHOUT the raw recordings (modelV4/rawdata, 22 GB, not in git).
# Test and training data are replayed from the feature tables saved in git: same status, health and alarms;
# no waveform or spectrum, no simulated sensor chain, no B01. Live sensors work as usual. Port 8051.
exec "$(dirname "$0")/start_machine_guardian.sh" --saved-features --port 8051 "$@"
