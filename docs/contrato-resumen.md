# Contrato de resumen del negocio

Toda app de negocio (la tienda **SCMoviltec**, el taller **Moviltec** y las que vengan) entrega estos dos datos **iguales**. Así, más adelante, una cuenta principal podrá juntar varias tiendas y talleres sin saber cómo funciona cada una por dentro.

- Versión del contrato: **1**. Primera app que lo entrega: SCMoviltec 1.8.0.
- Si un día hay que cambiar algo, se **agregan** campos nuevos. Nunca se quita ni se renombra uno de estos.

## Cómo se pide

- **En el local:** `http://<IP del PC>:8765`, por el Wi-Fi del local.
- **De lejos:** `https://<nombre-del-pc>.<tailnet>.ts.net:9765`, por Tailscale.
- Cada petición lleva el token del celular emparejado: `Authorization: Bearer <token>`.
- Sin token, o con uno desconectado, la respuesta es `401` con `{"ok": false, "emparejar": true, ...}`.

## `GET /api/v1/negocio`

```json
{ "id": "a6c6a53b-d28c-4b2b-8ae1-62672f67b89c", "nombre": "SC Móvil Tec", "tipo": "tienda", "app": "scmoviltec", "version": "1.8.0" }
```

| Campo | Qué es |
|---|---|
| `id` | Es el UUID del negocio. Se crea una sola vez, se guarda en `config.json` (`negocio.id`) y nunca cambia. |
| `nombre` | Se edita en el PC (Celulares → Nombre de la tienda). |
| `tipo` | `"tienda"` o `"taller"`. |
| `app` | `"scmoviltec"` o `"moviltec"`. |
| `version` | Es la versión de la app que responde. |

## `GET /api/v1/resumen?periodo=dia|mes&fecha=AAAA-MM-DD`

- `periodo` vale `dia` por defecto.
- `fecha` vale hoy por defecto. Con `periodo=mes`, la fecha puede ser cualquier día de ese mes.
- Si un valor no sirve, la respuesta es `400` con `{"ok": false, "error": "…"}`.

Ejemplo real: el día 2026-12-25, pedido por el **dueño**.

```json
{
  "negocio_id": "a6c6a53b-d28c-4b2b-8ae1-62672f67b89c",
  "periodo": "dia",
  "desde": "2026-12-25",
  "hasta": "2026-12-26",
  "moneda": "COP",
  "vendido": 83000,
  "ventas": 3,
  "por_metodo": { "Nequi": 35000, "Efectivo": 30000, "Nu": 18000 },
  "gastos": 23000,
  "compras": 450000,
  "ganancia": 61000,
  "meta": { "monto": 451613, "avance": 18 },
  "pendientes": { "deudas_vencidas": 180000, "por_vencer_7d": 1200000, "facturas_por_pagar": 450000 },
  "por_persona": [
    { "nombre": "PC", "vendido": 65000, "ventas": 2 },
    { "nombre": "Laura", "vendido": 18000, "ventas": 1 }
  ]
}
```

El mismo día, pedido por una **vendedora**: todo igual, salvo dos campos.

```json
  "compras": null,
  "ganancia": null,
```

### Qué es cada campo

**Reglas generales:**

- Todos los montos van en **pesos enteros**, sin decimales.
- `desde` cuenta: es el primer día del periodo.
- `hasta` **no cuenta**: es el día siguiente al último. Por ejemplo, el mes de diciembre va de `2026-12-01` a `2027-01-01`.

| Campo | Qué es |
|---|---|
| `vendido` | Lo que se cobró en el periodo, sin contar las ventas anuladas. |
| `ventas` | Cuántas ventas hubo. |
| `por_metodo` | Lo cobrado por cada método de pago. Los nombres son los que usa el negocio, y un método sin ventas no aparece. |
| `gastos` | Los gastos del día anotados en el periodo (almuerzo, bolsas…). |
| `compras` | Lo que se invirtió en mercancía (en la tienda) o en repuestos (en el taller) en el periodo. Sale `null` para la vendedora. |
| `ganancia` | Lo vendido menos lo que costó lo vendido. **No** le resta los gastos. Sale `null` para la vendedora. |
| `meta.monto` | Con `mes`, la meta del mes. Con `dia`, lo que el plan pide generar ese día. |
| `meta.avance` | El porcentaje entero de `vendido` sobre `meta.monto`. Sin meta, vale `0`. |
| `pendientes.deudas_vencidas` | Lo que falta pagar de las deudas y los gastos fijos ya vencidos. |
| `pendientes.por_vencer_7d` | Lo que vence en los próximos 7 días. |
| `pendientes.facturas_por_pagar` | Lo que se les debe a los proveedores. |
| `por_persona` | Lo vendido por cada quien, de mayor a menor. Los celulares aparecen con el nombre de la persona, y lo que se vendió en el PC aparece como `"PC"`. |

**Ojo con `pendientes`:** siempre se calcula con la fecha de **hoy**, sea cual sea la `fecha` pedida. Es lo que hay por pagar ahora.

## Para implementarlo en otra app (por ejemplo Moviltec)

1. Crea el `id` una sola vez con `uuid4` y guárdalo en la configuración. Agrega un campo para editar el nombre.
2. Responde las dos rutas con los mismos nombres de campo, los mismos tipos y montos enteros.
3. En el taller, `compras` son los repuestos comprados en el periodo y `vendido` es lo que se cobró por reparaciones y ventas.
4. Si la app tiene roles, `ganancia` y `compras` salen en `null` para quien no es dueño, y eso lo decide el **servidor**.
5. Prueba que el ejemplo de arriba se pueda leer con el mismo código en las dos apps.
