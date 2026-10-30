@echo off
rem Song editor in the browser: listen, see beats / instruments / cues, correct them, save and rebuild.
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py -3
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
%PY% maestro_mods.py ui
pause
