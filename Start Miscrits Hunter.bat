@echo off
cd /d "%~dp0"
if exist "..\.venv\Scripts\pythonw.exe" (
    start "" "..\.venv\Scripts\pythonw.exe" miscrits_ui.py
) else (
    start "" pythonw miscrits_ui.py
)
