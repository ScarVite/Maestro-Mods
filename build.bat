@echo off
rem Double-click: build every song in songs\ and install it into Maestro.
rem Drop audio files onto this file: copy them into songs\ first, then build and install.
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py -3
%PY% maestro_mods.py build %*
pause
