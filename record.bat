@echo off
rem Double-click before playing: snapshots the save game, then after you play (press Enter) writes a report of
rem what the game saved (scores, accuracy, unscored points) to sessions\ to share.
cd /d "%~dp0"
set PY=python
where python >/dev/null 2>/dev/null || set PY=py -3
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
%PY% tools\record.py %*
pause
