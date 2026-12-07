# Guía de uso

Abre `Inventario.exe` (doble clic). Los datos se guardan solos en la carpeta `datos/` junto al `.exe`.

## 1. Registrar inventario
1. Ve a **Inventario** → **+ Producto**.
2. Completa nombre, código (opcional), categoría, costo, precio de venta, stock inicial y el **stock mínimo** (para recibir alerta).
3. Cuando llegue mercancía nueva usa **+ Stock** en la fila del producto. Para mermas o pérdidas escribe una cantidad negativa.

## 2. Registrar ventas
1. Ve a **Ventas**, escribe en el buscador y presiona **Enter** (↑/↓ para elegir).
2. Ajusta cantidad o precio en el carrito si hace falta (descuentos).
3. Agrega una nota (cliente, método de pago) y pulsa **Registrar venta**. El stock baja automáticamente.
4. Si te equivocas, **Anular** en el historial devuelve el stock.

## 3. Reportes
- **Diario / Mensual / Trimestral / Anual** con total vendido, ganancia bruta, nº de ventas, unidades y ticket promedio.
- Cambia la fecha para ver periodos anteriores.
- **Exportar a Obsidian** guarda el reporte como nota en `Reportes/`.

## Atajos
| Atajo | Acción |
|---|---|
| `Alt+1..4` | Inicio, Inventario, Ventas, Reportes |
| `Ctrl+F` | Ir al buscador |
| `Enter` | Agregar producto sugerido a la venta |
| `Esc` | Limpiar búsqueda |

## Copias de seguridad
Toda la información está en **un solo archivo**: `datos/inventario.db`. Copiarlo = respaldo completo. (Haz la copia con la app cerrada.)

Volver a [[Inicio]]
