@echo off
cd /d "%~dp0.."
echo Starting SO-101 JARVIS (mock mode)...
python -m webapp.server --port 8765 --mock --open
pause
