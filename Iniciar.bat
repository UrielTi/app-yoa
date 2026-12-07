@echo off
REM Abre la app sin usar el .exe (util si Windows bloquea Inventario.exe por no estar firmado).
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" "src\app.py"
