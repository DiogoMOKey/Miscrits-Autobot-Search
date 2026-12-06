@echo off
cd /d "%~dp0"
if exist "..\.venv\Scripts\pythonw.exe" (
    start "" "..\.venv\Scripts\pythonw.exe" app\miscrits_ui.py
) else (
    start "" pythonw app\miscrits_ui.py
)
