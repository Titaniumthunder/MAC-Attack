@echo off
rem Windows: the dashboard for a computer WITHOUT the raw recordings (modelV4\rawdata, 22 GB, not in git).
rem Test and training data are replayed from the feature tables saved in git: same status, health and alarms;
rem no waveform or spectrum, no simulated sensor chain, no B01. Live sensors work as usual. Opens on port 8051, so it
rem can run next to the full dashboard (port 8050). Mac: "Start Machine Guardian (no raw data).command".
call "%~dp0Start Machine Guardian.bat" --saved-features --port 8051 %*
