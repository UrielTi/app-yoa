# Arquitectura

```
Inventario/
├── Inventario.exe        ← la app (generada)
├── construir.bat         ← regenera el .exe
├── datos/inventario.db   ← TODOS los datos (se crea al primer uso)
├── src/
│   ├── app.py            ← backend: Python + SQLite, expone la API a la interfaz
│   └── ui/               ← interfaz: index.html, estilos.css, app.js
└── Boveda/               ← esta bóveda de Obsidian
```

## Cómo funciona
- **pywebview** abre una ventana nativa de Windows que muestra la interfaz HTML.
- La interfaz llama a funciones de Python (`window.pywebview.api.*`): `listar_productos`, `registrar_venta`, `resumen`, etc.
- **Reactiva**: cada acción (crear producto, vender, anular) vuelve a pedir los datos y repinta la vista; los buscadores filtran mientras escribes.

## Base de datos
| Tabla | Contenido |
|---|---|
| `productos` | código, nombre, categoría, costo, precio, stock, stock mínimo |
| `entradas` | cada ingreso o ajuste de mercancía (historial de stock) |
| `ventas` | fecha, total, costo, nota, si está anulada |
| `venta_items` | productos de cada venta con el precio y costo de ese momento |

- La **ganancia bruta** = total vendido − costo de lo vendido (con el costo vigente al momento de la venta).
- Eliminar un producto lo **archiva**: desaparece de la lista pero las ventas pasadas siguen intactas.

Volver a [[Inicio]]
