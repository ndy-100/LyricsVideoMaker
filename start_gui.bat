@echo off
cd /d "%~dp0"
if exist .venv\Scripts\pythonw.exe (
  start "" .venv\Scripts\pythonw.exe s2v_gui.pyw
) else (
  start "" pythonw s2v_gui.pyw
)
