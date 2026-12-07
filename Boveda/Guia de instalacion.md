# Guía de instalación — qué necesitamos

## Para *usar* la app
Nada más que Windows 10/11. `Inventario.exe` es autónomo (usa el motor WebView2 de Edge que ya trae Windows).

## Para *modificar* la app y regenerar el .exe
| Herramienta | Para qué | Estado en este PC |
|---|---|---|
| Python 3.12 | Lenguaje del backend | ✅ instalado |
| `pywebview` | Ventana nativa con la interfaz HTML | ✅ en `.venv` |
| `pyinstaller` | Empaqueta todo en `Inventario.exe` | ✅ en `.venv` |
| SQLite | Base de datos | ✅ viene con Python |

Si alguna vez hay que recrear el entorno (por ejemplo en otro PC), en PowerShell dentro de la carpeta `Inventario`:
```powershell
python -m venv .venv
.venv\Scripts\pip install pywebview pyinstaller
```
Luego doble clic en **`construir.bat`** → genera `Inventario.exe` nuevo.

Para probar sin empaquetar: `.venv\Scripts\python src\app.py --debug` (abre la app con herramientas de desarrollador).

## Extensiones recomendadas de VS Code (opcional)
- **Python** (Microsoft) — edición y depuración del backend
- **SQLite Viewer** — ver `datos/inventario.db` por dentro
- **Prettier** — formato de HTML/CSS/JS

## Plugins de Obsidian recomendados (opcional)
Ajustes → Plugins comunitarios → Explorar:
- **Dataview** — convierte los reportes exportados en tablas (ya usado en [[Inicio]])
- **Charts** — gráficos dentro de las notas
- **Calendar** — navegar las notas diarias

Volver a [[Inicio]]
