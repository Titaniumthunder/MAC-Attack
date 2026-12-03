#!/bin/bash
# macOS: the dashboard for a computer WITHOUT the raw recordings (modelV4/rawdata, 22 GB, not in git).
# Test and training data are replayed from the feature tables saved in git: same status, health and alarms;
# no waveform or spectrum, no simulated sensor chain, no B01. Live sensors work as usual. Opens on port 8051, so it can
# run next to the full dashboard (port 8050). If macOS says it cannot be opened: right-click it > Open, once.
exec "$(dirname "$0")/Start Machine Guardian.command" --saved-features --port 8051 "$@"
