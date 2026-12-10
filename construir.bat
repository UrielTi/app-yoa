@echo off
REM Genera Inventario.exe en esta carpeta. Requiere el entorno .venv (ver Boveda\Guia de instalacion.md).
cd /d "%~dp0"
.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name Inventario --icon "%~dp0src\ui\icono.ico" --add-data "%~dp0src\ui;ui" --distpath . --workpath build --specpath build src\app.py
echo.
echo Listo: Inventario.exe
pause
