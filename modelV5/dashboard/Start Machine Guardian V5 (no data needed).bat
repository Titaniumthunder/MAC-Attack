@echo off
rem Windows: the dashboard for a computer without the recordings (they are large and not in git). It plays the measurements saved
rem in modelV5\data instead: same results, no picture of the vibration. Live sensors work as usual.
rem It can run next to the other one. Mac: "Start Machine Guardian V5 (no data needed).command".
call "%~dp0Start Machine Guardian V5.bat" --saved %*
