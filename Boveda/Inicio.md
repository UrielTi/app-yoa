# Inventario — Centro de control

App local para registrar **inventario** y **ventas**, con reportes diarios, mensuales, trimestrales y anuales.

## Notas del proyecto
- [[Guia de uso]]: cómo usar la app día a día
- [[Guia de instalacion]]: qué se necesita y cómo volver a generar el `.exe`
- [[Celular y actualizaciones]]: fotos por Wi-Fi y cómo publicar versiones
- [[Arquitectura]]: cómo está hecha por dentro
- [[Hoja de ruta]]: ideas y próximas mejoras
- [[Decisiones]]: por qué se eligió cada cosa

## Reportes exportados
Los reportes llegan a la carpeta `Reportes/` cuando usas **Reportes → Exportar a Obsidian** en la app.

```dataview
TABLE periodo, total, ganancia, ventas, unidades
FROM "Reportes"
SORT desde DESC
```
> [!tip] La tabla de arriba necesita el plugin comunitario **Dataview** (ver [[Guia de instalacion]]). Sin él, abre la carpeta `Reportes/` directamente.
