@echo off
rem Double-click: build every song in songs\ and install it into Maestro.
rem Drop audio files onto this file: copy them into songs\ first, then build and install.
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py -3
rem With setup.bat done, use its environment (instrument detection).
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
%PY% maestro_mods.py build %*
pause
