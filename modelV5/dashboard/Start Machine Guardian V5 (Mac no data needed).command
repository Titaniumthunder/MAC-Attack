#!/bin/bash
# macOS: the dashboard for a computer without the recordings (they are large and not in git). It plays the measurements saved in
# modelV5/data instead: same results, no picture of the vibration. Live sensors work as usual. It can run next to the other one.
# If macOS says it cannot be opened: right-click it > Open, once.
exec bash "$(dirname "$0")/Start Machine Guardian V5 (Mac).command" --saved "$@"
