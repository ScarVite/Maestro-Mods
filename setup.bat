@echo off
rem One-time setup of instrument detection (choir, drums, piano, strings, brass, ... -> who you point at).
rem Installs PyTorch (CPU) + Hugging Face transformers into .venv and downloads the AST AudioSet model (~650 MB).
rem Builds work without it too; they then use frequency bands for the cues.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto install
for %%v in (3.14 3.13 3.12 3.11) do (
    py -%%v -c "" >nul 2>nul && (py -%%v -m venv .venv & goto install)
)
python -m venv .venv || (echo Python 3.11 - 3.14 is needed: https://www.python.org/downloads/ & pause & exit /b 1)
:install
.venv\Scripts\python.exe -m pip install --upgrade pip || goto failed
.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu || goto failed
.venv\Scripts\python.exe -m pip install transformers || goto failed
.venv\Scripts\python.exe -c "from kit import detect; detect.load(); print('Instrument detection is ready.')" || goto failed
pause
exit /b 0
:failed
echo Setup failed, see the messages above. Builds still work without detection.
pause
exit /b 1
