@echo off
REM Corre las pruebas automáticas del backend (no toca tus datos: usan carpetas temporales).
cd /d "%~dp0"
.venv\Scripts\python -X utf8 -m unittest discover -s tests -v
echo.
pause
