@echo off
rem One-time setup of instrument detection (choir, drums, piano, strings, brass, ... -> who you point at).
rem Installs PyTorch + Hugging Face transformers into .venv and downloads the AST AudioSet model (~650 MB),
rem plus the neural beat tracker beat_this (CPJKU, MIT, ~80 MB) that puts gestures on the beat.
rem With an NVIDIA graphics card PyTorch comes with CUDA (~2.5 GB) and detection runs on the GPU (seconds per song).
rem Builds work without it too; they then use frequency bands for the cues. Run it again any time to repair/upgrade.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto install
for %%v in (3.14 3.13 3.12 3.11) do (
    py -%%v -c "" >/dev/null 2>/dev/null && (py -%%v -m venv .venv & goto install)
)
python -m venv .venv || (echo Python 3.11 - 3.14 is needed: https://www.python.org/downloads/ & pause & exit /b 1)
:install
.venv\Scripts\python.exe -m pip install --upgrade pip || goto failed
set TORCH=https://download.pytorch.org/whl/cpu
where nvidia-smi >/dev/null 2>/dev/null && set TORCH=https://download.pytorch.org/whl/cu128
if "%TORCH%"=="https://download.pytorch.org/whl/cpu" goto cpu
echo NVIDIA graphics card found: installing PyTorch with CUDA so detection runs on the GPU.
.venv\Scripts\python.exe -m pip install torch --index-url %TORCH% || goto cpu
rem replaces an earlier CPU-only install
.venv\Scripts\python.exe -c "import torch, sys; sys.exit(not torch.cuda.is_available())" && goto rest
.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url %TORCH% || goto cpu
goto rest
:cpu
.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu || goto failed
:rest
.venv\Scripts\python.exe -m pip install transformers beat-this || goto failed
.venv\Scripts\python.exe -c "from kit import detect; detect.load(); from beat_this.inference import Audio2Beats; Audio2Beats('final0'); print('Instrument detection is ready, running on', detect.device().upper())" || goto failed
pause
exit /b 0
:failed
echo Setup failed, see the messages above. Builds still work without detection.
pause
exit /b 1
