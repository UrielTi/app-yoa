# Inventario

App local para Windows: inventario, ventas y reportes (diario, mensual, trimestral y anual), con fotos de productos tomadas desde el celular por Wi-Fi.

- **Usar:** descarga `Inventario.exe` desde [Releases](https://github.com/UrielTi/app-yoa/releases/latest) y ábrelo. Los datos se guardan en `datos/` junto al `.exe`.
- **Desarrollar:** `python -m venv .venv && .venv\Scripts\pip install -r requirements.txt`, luego `Iniciar.bat`. Para generar el `.exe`: `construir.bat`.
- **Publicar versión:** `git tag v1.1.0 && git push origin v1.1.0` (GitHub Actions compila y publica).

Más detalles en la carpeta `Boveda/` (se abre con Obsidian).
