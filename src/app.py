"""Inventario — app local de inventario y ventas.

Backend en Python + SQLite. La interfaz es HTML/CSS/JS servida dentro de una
ventana nativa (pywebview usa el WebView2 de Edge que ya trae Windows 11).
"""
import json
import math
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import unicodedata
import urllib.request
import uuid
import datetime as dt
import functools
import hashlib
import inspect
from contextlib import contextmanager
from pathlib import Path

import segno
import webview

import corrector
import energia
import instancia
import servidor
import tailscale

APP_NAME = "SCMoviltec · Ventas e inventario"
VERSION = "1.8.4"
# "usuario/repositorio" público en GitHub donde se publican los Releases con el .exe.
# Vacío = el actualizador queda apagado.
GITHUB_REPO = "UrielTi/app-yoa"


# ---------------------------------------------------------------- rutas
def base_dir() -> Path:
    """Carpeta donde viven los datos: junto al .exe (o junto al proyecto en desarrollo)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def script_actualizacion(nuevo: Path, exe: Path, pid: int) -> str:
    """Script que reemplaza el .exe cuando la app ya cerró: espera al proceso, reintenta
    mientras el archivo siga bloqueado (antivirus, OneDrive) y deja un registro."""
    return "\r\n".join([
        "@echo off", "setlocal",
        f'set "LOG={exe.parent / "actualizar.log"}"',
        'echo [%date% %time%] Actualizando... > "%LOG%"',
        "set /a n=0",
        ":esperar",  # hasta 30 s a que termine la app
        f'"%SystemRoot%\\System32\\tasklist.exe" /fi "PID eq {pid}" /nh 2>nul | "%SystemRoot%\\System32\\find.exe" " {pid} " >nul || goto mover',
        "set /a n+=1", "if %n% geq 30 goto mover",
        '"%SystemRoot%\\System32\\ping.exe" 127.0.0.1 -n 2 >nul', "goto esperar",
        ":mover", "set /a n=0",
        ":reintentar",  # hasta 60 intentos, uno por segundo
        f'move /y "{nuevo}" "{exe}" >nul 2>>"%LOG%" && goto listo',
        "set /a n+=1", "if %n% geq 60 goto fallo",
        '"%SystemRoot%\\System32\\ping.exe" 127.0.0.1 -n 2 >nul', "goto reintentar",
        ":fallo", 'echo [%date% %time%] ERROR: no se pudo reemplazar el programa >> "%LOG%"', "goto abrir",
        ":listo", 'echo [%date% %time%] Listo: version nueva instalada >> "%LOG%"',
        ":abrir", f'start "" "{exe}"',
        'del "%~f0"', ""])


def recurso(rel: str) -> str:
    """Ruta a archivos empaquetados (la carpeta ui)."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return str(root / rel)


DATA_DIR = Path(os.environ.get("INVENTARIO_DATOS") or base_dir() / "datos")
DB_PATH = DATA_DIR / "inventario.db"
FOTOS_DIR = DATA_DIR / "fotos"
CONFIG_PATH = DATA_DIR / "config.json"
RAPIDO_PATH = DATA_DIR / "rapido.db"   # modo RÁPIDO: base aparte, el inventario principal no la toca
VAULT_REPORTES = base_dir() / "Boveda" / "Reportes"


# ---------------------------------------------------------------- base de datos
ESQUEMA = """
CREATE TABLE IF NOT EXISTS productos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo      TEXT UNIQUE,
    nombre      TEXT NOT NULL,
    categoria   TEXT DEFAULT '',
    costo       REAL NOT NULL DEFAULT 0,
    precio      REAL NOT NULL DEFAULT 0,
    stock       INTEGER NOT NULL DEFAULT 0,
    stock_min   INTEGER NOT NULL DEFAULT 0,
    activo      INTEGER NOT NULL DEFAULT 1,
    foto        TEXT,
    creado      TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entradas (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    cantidad    INTEGER NOT NULL,
    costo_unit  REAL NOT NULL DEFAULT 0,
    nota        TEXT DEFAULT '',
    fecha       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ventas (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha    TEXT NOT NULL,
    total    REAL NOT NULL,
    costo    REAL NOT NULL,
    nota     TEXT DEFAULT '',
    anulada  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS venta_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id    INTEGER NOT NULL REFERENCES ventas(id),
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    nombre      TEXT NOT NULL,
    cantidad    INTEGER NOT NULL,
    precio_unit REAL NOT NULL,
    costo_unit  REAL NOT NULL,
    subtotal    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ventas_fecha ON ventas(fecha);
CREATE INDEX IF NOT EXISTS ix_items_venta ON venta_items(venta_id);
CREATE TABLE IF NOT EXISTS metas (
    mes    TEXT PRIMARY KEY,           -- «2026-12»
    monto  REAL NOT NULL               -- cuánto se quiere facturar ese mes
);
CREATE TABLE IF NOT EXISTS recordatorios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    texto       TEXT NOT NULL,
    nota        TEXT DEFAULT '',
    creado      TEXT NOT NULL,
    resuelto    INTEGER NOT NULL DEFAULT 0,
    resuelto_en TEXT
);
CREATE TABLE IF NOT EXISTS tipos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    categoria TEXT DEFAULT '',
    creado    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS referencias (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS producto_refs (
    producto_id   INTEGER NOT NULL REFERENCES productos(id),
    referencia_id INTEGER NOT NULL REFERENCES referencias(id),
    PRIMARY KEY (producto_id, referencia_id)
);
"""


# Apartados (separados): el cliente abona una parte, el producto queda reservado en la tienda
# y se entrega al pagar el resto. Al entregarlo se convierte en una venta (método «Apartado»).
ESQUEMA_APARTADOS = """
CREATE TABLE IF NOT EXISTS apartados (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha       TEXT NOT NULL,
    cliente     TEXT NOT NULL,
    telefono    TEXT DEFAULT '',
    nota        TEXT DEFAULT '',
    subtotal    REAL NOT NULL,
    descuento   REAL NOT NULL DEFAULT 0,
    total       REAL NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'pendiente',   -- pendiente | entregado | cancelado
    cerrado_en  TEXT,
    venta_id    INTEGER                              -- venta creada al entregarlo
);
CREATE TABLE IF NOT EXISTS apartado_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    apartado_id  INTEGER NOT NULL REFERENCES apartados(id),
    origen       TEXT NOT NULL,                      -- 'principal' o 'rapido'
    producto_id  INTEGER NOT NULL,
    nombre       TEXT NOT NULL,
    cantidad     INTEGER NOT NULL,
    precio_lista REAL NOT NULL,
    precio_unit  REAL NOT NULL,
    subtotal     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS abonos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    apartado_id INTEGER NOT NULL REFERENCES apartados(id),
    fecha       TEXT NOT NULL,
    monto       REAL NOT NULL,
    metodo      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_abonos_fecha ON abonos(fecha);
"""
ESQUEMA_EXTRA = """
CREATE TABLE IF NOT EXISTS actividad (      -- bitácora de cambios: ediciones, anulaciones, comprobantes…
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha  TEXT NOT NULL,
    tipo   TEXT NOT NULL,       -- 'cambio', 'anulada', 'comprobante', 'eliminado', 'gasto'
    texto  TEXT NOT NULL,
    origen TEXT NOT NULL DEFAULT ''   -- 'rapido' o 'ventas' cuando aplica
);
CREATE INDEX IF NOT EXISTS ix_actividad_fecha ON actividad(fecha);
CREATE TABLE IF NOT EXISTS gastos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha     TEXT NOT NULL,
    concepto  TEXT NOT NULL,
    monto     REAL NOT NULL,
    metodo    TEXT NOT NULL DEFAULT 'Efectivo',
    anulado   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_gastos_fecha ON gastos(fecha);
CREATE TABLE IF NOT EXISTS anotaciones (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    producto    TEXT NOT NULL,          -- «Vidrio A15», «Estuche 360 Y9»
    modelos     TEXT NOT NULL,          -- a qué marcas o modelos: «A16, A17»
    sirve       INTEGER NOT NULL DEFAULT 1,   -- 1 le sirve, 0 NO le sirve
    nota        TEXT DEFAULT '',
    creado      TEXT NOT NULL,
    actualizado TEXT NOT NULL,
    activo      INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS proveedores (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre    TEXT NOT NULL,
    contacto  TEXT DEFAULT '',     -- a quién se le compra y su teléfono
    creado    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS facturas (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    proveedor_id INTEGER NOT NULL REFERENCES proveedores(id),
    fecha        TEXT NOT NULL,          -- día de la compra
    numero       TEXT DEFAULT '',        -- número de la factura (opcional)
    descripcion  TEXT NOT NULL,          -- qué se compró: «20 vidrios A15, 10 estuches»
    categoria    TEXT DEFAULT '',        -- Vidrios, Estuches, Cargadores, Accesorios…
    total        REAL NOT NULL,
    modalidad    TEXT NOT NULL DEFAULT 'contado',   -- 'contado' (pagada de una) o 'credito' (se paga después)
    fecha_pago   TEXT,                   -- hasta cuándo pagarla (crédito)
    notas        TEXT DEFAULT '',
    foto         TEXT,
    anulada      INTEGER NOT NULL DEFAULT 0,
    creado       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pagos_factura (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    factura_id INTEGER NOT NULL REFERENCES facturas(id),
    fecha      TEXT NOT NULL,
    monto      REAL NOT NULL,
    metodo     TEXT NOT NULL DEFAULT 'Efectivo',
    nota       TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_facturas_fecha ON facturas(fecha);
CREATE INDEX IF NOT EXISTS ix_pagos_factura ON pagos_factura(factura_id);
"""
CATEGORIAS_COMPRA = ["Vidrios", "Estuches", "Cargadores", "Cables", "Audífonos", "Accesorios", "Otros"]

METODO_APARTADO = "Apartado"   # método de la venta que nace al entregar un apartado (su plata entró en los abonos)


ESQUEMA_RAPIDO = """
CREATE TABLE IF NOT EXISTS productos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre       TEXT NOT NULL,
    precio       REAL NOT NULL DEFAULT 0,
    activo       INTEGER NOT NULL DEFAULT 1,
    creado       TEXT NOT NULL,
    actualizado  TEXT NOT NULL,
    principal_id INTEGER,          -- producto del inventario principal al que se extrajo
    extraido_en  TEXT
);
CREATE TABLE IF NOT EXISTS ventas (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha        TEXT NOT NULL,
    subtotal     REAL NOT NULL,
    descuento    REAL NOT NULL DEFAULT 0,
    total        REAL NOT NULL,
    metodo_pago  TEXT NOT NULL,
    nota         TEXT DEFAULT '',
    anulada      INTEGER NOT NULL DEFAULT 0,
    principal_id INTEGER,          -- venta del inventario principal creada al extraerla
    extraida_en  TEXT
);
CREATE TABLE IF NOT EXISTS venta_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id     INTEGER NOT NULL REFERENCES ventas(id),
    origen       TEXT NOT NULL,    -- 'rapido' (producto rápido) o 'principal' (del inventario principal)
    producto_id  INTEGER NOT NULL,
    nombre       TEXT NOT NULL,
    cantidad     INTEGER NOT NULL,
    precio_lista REAL NOT NULL,
    precio_unit  REAL NOT NULL,
    subtotal     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS extracciones (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha    TEXT NOT NULL,
    clase    TEXT NOT NULL,      -- 'productos' o 'ventas'
    resumen  TEXT NOT NULL,
    datos    TEXT NOT NULL,      -- JSON con todo lo creado, para poder deshacerlo
    deshecha INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_rventas_fecha ON ventas(fecha);
CREATE INDEX IF NOT EXISTS ix_ritems_venta ON venta_items(venta_id);
"""


# Deudas y gastos fijos: arriendo, servicios, préstamos… (pagos mensuales o de una sola vez).
CATEGORIAS_DEUDA = ["Arriendo", "Servicios", "Internet", "Préstamo", "Proveedor", "Nómina", "Otro"]
ESQUEMA_DEUDAS = """
CREATE TABLE IF NOT EXISTS deudas (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre      TEXT NOT NULL,              -- «Arriendo del local», «Luz»
    categoria   TEXT NOT NULL DEFAULT 'Otro',
    monto       REAL NOT NULL,              -- valor de cada pago
    frecuencia  TEXT NOT NULL DEFAULT 'mensual',   -- 'mensual' o 'unica'
    dia_pago    INTEGER,                    -- 1–31 si es mensual (en un mes corto, el último día)
    vence       TEXT,                       -- fecha límite si es de un solo pago
    aviso_dias  INTEGER NOT NULL DEFAULT 5, -- cuántos días antes recordar
    desde       TEXT NOT NULL,              -- desde cuándo cuenta (el próximo mes si lo de este ya se pagó)
    acreedor    TEXT DEFAULT '',            -- a quién se le paga
    notas       TEXT DEFAULT '',            -- número de cuenta, referencia…
    activa      INTEGER NOT NULL DEFAULT 1, -- 0 = pausada, ya no recuerda
    borrado     INTEGER NOT NULL DEFAULT 0,
    creado      TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deuda_pagos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    deuda_id  INTEGER NOT NULL REFERENCES deudas(id),
    periodo   TEXT NOT NULL,               -- «2026-12» o «unica»
    monto     REAL NOT NULL,
    metodo    TEXT NOT NULL DEFAULT 'Efectivo',
    fecha     TEXT NOT NULL,
    foto      TEXT,                        -- comprobante (opcional)
    anulado   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_deuda_pagos ON deuda_pagos(deuda_id);
CREATE TABLE IF NOT EXISTS deuda_fotos (    -- facturas y recibos ligados a la deuda
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    deuda_id  INTEGER NOT NULL REFERENCES deudas(id),
    archivo   TEXT NOT NULL,
    creado    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS avisos_vistos (  -- recordatorios ya mostrados (uno al día por deuda y periodo)
    clave TEXT PRIMARY KEY,
    fecha TEXT NOT NULL
);
"""


# Celulares emparejados (dueño o vendedora) y las peticiones ya atendidas (para no registrar dos veces).
ROLES = {"dueno": "Dueño", "vendedora": "Vendedora"}
ESQUEMA_CELULARES = """
CREATE TABLE IF NOT EXISTS dispositivos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre      TEXT NOT NULL,              -- quién lo usa: «Laura»
    rol         TEXT NOT NULL,              -- 'dueno' o 'vendedora'
    token_hash  TEXT NOT NULL UNIQUE,       -- SHA-256 del token del celular (el token no se guarda)
    creado      TEXT NOT NULL,
    ultimo_uso  TEXT,
    ultima_ip   TEXT DEFAULT '',
    donde       TEXT DEFAULT '',            -- 'local' (Wi-Fi de la tienda) o 'lejos' (Tailscale)
    activo      INTEGER NOT NULL DEFAULT 1, -- 0 = desconectado desde el PC (no se borra)
    desconectado_en TEXT
);
CREATE TABLE IF NOT EXISTS peticiones (     -- cada escritura del celular lleva un uid: si llega dos veces, misma respuesta
    uid            TEXT PRIMARY KEY,
    dispositivo_id INTEGER NOT NULL,
    fecha          TEXT NOT NULL,
    ruta           TEXT DEFAULT '',
    respuesta      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_peticiones_fecha ON peticiones(fecha);
CREATE TABLE IF NOT EXISTS celular_llaves ( -- llaves extra de un celular que ya estaba (volvió a escanear sin su llave)
    token_hash     TEXT PRIMARY KEY,        -- SHA-256, igual que dispositivos.token_hash
    dispositivo_id INTEGER NOT NULL,
    creado         TEXT NOT NULL
);
"""
# Ventas por día: cuánto efectivo había en caja y lo que sobró (ventas que se olvidó anotar; suma al total vendido)
ESQUEMA_CAJA = """
CREATE TABLE IF NOT EXISTS dia_caja (
    fecha       TEXT PRIMARY KEY,           -- AAAA-MM-DD
    caja        REAL,                       -- efectivo contado en caja ese día (NULL = no se anotó)
    sobrante    REAL NOT NULL DEFAULT 0,    -- plata de más en efectivo por ventas que no se anotaron: suma al efectivo y al total
    sobrante_cuenta REAL NOT NULL DEFAULT 0, -- plata de más que apareció en la cuenta bancaria: suma a transferencias y al total
    actualizado TEXT,
    quien       TEXT DEFAULT ''
);
"""
# columnas «quién lo hizo» que se agregan a tablas que ya existen
COLUMNAS_DISPOSITIVO = {"productos": "dispositivo_id INTEGER", "ventas": "dispositivo_id INTEGER",
                        "deuda_pagos": "dispositivo_id INTEGER", "pagos_factura": "dispositivo_id INTEGER",
                        "actividad": "dispositivo_id INTEGER"}

# El celular que está haciendo la petición en este hilo (None = el PC).
_CELULAR = threading.local()


def celular_actual() -> dict | None:
    return getattr(_CELULAR, "d", None)


def _did():
    d = celular_actual()
    return d["id"] if d else None


def quien_txt(d: dict | None = None) -> str:
    """«Laura (celular)» o «PC»."""
    d = d if d is not None else celular_actual()
    return f"{d['nombre']} (celular)" if d else "PC"


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode()).hexdigest()


def una_escritura_a_la_vez(fn):
    """Ventas y pagos del PC y de los celulares, de a una: así dos no venden el mismo último producto."""
    @functools.wraps(fn)
    def envoltura(self, *a, **k):
        with self.escritura:
            return fn(self, *a, **k)
    envoltura.__signature__ = inspect.signature(fn)   # pywebview lee los parámetros con getfullargspec
    return envoltura


def validar_deuda(d: dict) -> dict:
    """Revisa lo que llega del formulario. Devuelve los campos limpios o lanza ValueError con el motivo."""
    import calendar
    d = d or {}
    nombre = " ".join(str(d.get("nombre") or "").split())[:80]
    if not nombre:
        raise ValueError("Escribe qué es (ej.: Arriendo del local)")
    try:
        monto = round(float(d.get("monto")), 2)
    except (TypeError, ValueError):
        raise ValueError("Escribe el valor de cada pago") from None
    if not monto >= 0 or monto > 1e12:
        raise ValueError("El valor no puede ser negativo")
    frecuencia = str(d.get("frecuencia") or "mensual")
    if frecuencia not in ("mensual", "unica"):
        raise ValueError("Elige si es cada mes o un solo pago")
    dia_pago = vence = None
    if frecuencia == "mensual":
        try:
            dia_pago = int(d.get("dia_pago"))
        except (TypeError, ValueError):
            raise ValueError("Escribe el día del mes en que se paga (1 a 31)") from None
        if not 1 <= dia_pago <= 31:
            raise ValueError("El día de pago va de 1 a 31")
    elif d.get("vence"):
        try:
            vence = dt.date.fromisoformat(str(d["vence"])[:10]).isoformat()
        except ValueError:
            raise ValueError("La fecha límite no es válida") from None
    try:
        aviso = int(d.get("aviso_dias") if d.get("aviso_dias") not in (None, "") else 5)
    except (TypeError, ValueError):
        raise ValueError("Los días de aviso deben ser un número") from None
    if not 0 <= aviso <= 60:
        raise ValueError("Los días de aviso van de 0 a 60")
    categoria = str(d.get("categoria") or "Otro")
    if categoria not in CATEGORIAS_DEUDA:
        categoria = "Otro"
    hoy = dt.date.today()
    if d.get("ya_pagado") and frecuencia == "mensual":   # lo de este mes ya está pagado: cuenta desde el próximo
        desde = (hoy.replace(day=calendar.monthrange(hoy.year, hoy.month)[1]) + dt.timedelta(days=1)).isoformat()
    else:
        desde = hoy.isoformat()
    return {"nombre": nombre, "categoria": categoria, "monto": monto, "frecuencia": frecuencia, "dia_pago": dia_pago,
            "vence": vence, "aviso_dias": aviso, "desde": desde, "activa": 0 if d.get("activa") is False else 1,
            "acreedor": " ".join(str(d.get("acreedor") or "").split())[:120], "notas": str(d.get("notas") or "").strip()[:500]}


def validar_pago_deuda(deuda: dict, pagos: list, periodo: str, monto) -> float:
    """Un pago o abono: monto > 0, periodo válido para la deuda y no más de lo que falta. Lanza ValueError."""
    try:
        monto = round(float(monto), 2)
    except (TypeError, ValueError):
        raise ValueError("Escribe cuánto pagas") from None
    if not monto > 0:
        raise ValueError("El pago debe ser mayor que 0")
    periodo = str(periodo or "")
    if deuda["frecuencia"] == "unica":
        if periodo != "unica":
            raise ValueError("Periodo de pago no válido")
    elif not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", periodo):
        raise ValueError("Periodo de pago no válido")
    pagado = sum(float(x["monto"]) for x in pagos if x["periodo"] == periodo)
    falta = round(float(deuda["monto"]) - pagado, 2)
    if falta <= 0:
        raise ValueError("Ese pago ya está completo")
    if monto > falta + 0.005:
        raise ValueError(f"Solo faltan {dinero_txt(falta)} de ese pago")
    return monto


def proximo_pago_deuda(d: dict, hoy: dt.date):
    """El próximo pago pendiente de una deuda: {vence (date o None), periodo, falta}. Igual que proximoPago()
    de ui/deudas-datos.js (allá se calcula para la pantalla; aquí solo para el contrato de resumen)."""
    monto = float(d.get("monto") or 0)
    pagado = lambda per: sum(float(p["monto"] or 0) for p in d.get("pagos") or [] if p["periodo"] == per)
    if d.get("frecuencia") == "mensual":
        desde = dt.date.fromisoformat(str(d.get("desde") or d.get("creado") or hoy.isoformat())[:10])
        anio, mes = desde.year, desde.month - 1
        def fecha_pago(a, m):
            a, m = a + m // 12, m % 12
            ultimo = ((dt.date(a + (m == 11), (m + 1) % 12 + 1, 1)) - dt.timedelta(days=1)).day
            return dt.date(a, m + 1, min(max(1, int(d.get("dia_pago") or 1)), ultimo))
        if fecha_pago(anio, mes) < desde - dt.timedelta(days=1):
            mes += 1
        for _ in range(36):
            vence = fecha_pago(anio, mes)
            periodo = vence.strftime("%Y-%m")
            falta = monto - pagado(periodo)
            if falta > 0.005:
                return {"vence": vence, "periodo": periodo, "falta": falta}
            mes += 1
            if vence > hoy + dt.timedelta(days=400):
                break
        return None
    falta = monto - pagado("unica")
    vence = dt.date.fromisoformat(d["vence"][:10]) if d.get("vence") else None
    return {"vence": vence, "periodo": "unica", "falta": falta} if falta > 0.005 else None


def ahora() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def dinero_txt(v) -> str:
    """$12.500 (como en la pantalla)."""
    return "$" + f"{round(float(v or 0)):,}".replace(",", ".")


# Franjas del día: las ventas se registran en tandas (hubo bolea y se anotan después), así que
# la hora exacta no dice mucho; el lapso sí. Las 4 de siempre (10 a. m.–9 p. m.) y, si se vende
# más temprano o más tarde, bloques de 3 horas hacia atrás (7–10, 4–7…) o hacia adelante (9–12).
FRANJAS_BASE = [(10, 13), (13, 15), (15, 18), (18, 21)]
ABRE, CIERRA = 10, 21


def _hora_txt(h: int) -> str:
    h %= 24
    return "12 a. m." if h == 0 else f"{h} a. m." if h < 12 else "12 m." if h == 12 else f"{h - 12} p. m."


def _corta(h: int) -> str:
    h %= 24
    return "12" if h in (0, 12) else str(h if h < 12 else h - 12)


def franja_info(a: int, b: int) -> dict:
    return {"k": f"{a}-{b}", "desde": a, "hasta": b, "etiqueta": f"{_hora_txt(a)} – {_hora_txt(b)}",
            "corta": f"{_corta(a)}–{_corta(b)}", "hora": f"{(a * 60 + (b - a) * 30) // 60:02d}:{(a * 60 + (b - a) * 30) % 60:02d}:00",
            "extra": (a, b) not in FRANJAS_BASE}


def franja_rango(h: int) -> tuple:
    """Hora (0–23) → (desde, hasta) de su franja."""
    for a, b in FRANJAS_BASE:
        if a <= h < b:
            return a, b
    if h >= CIERRA:   # de noche, de a 3 horas: 9–12
        a = CIERRA + 3 * ((h - CIERRA) // 3)
        return a, min(a + 3, 24)
    b = ABRE - 3 * ((ABRE - 1 - h) // 3)   # temprano, de a 3 horas hacia atrás: 7–10, 4–7, 1–4, 0–1
    return max(b - 3, 0), b


def franja_de(fecha: str) -> str:
    """«2026-12-24T14:20:00» → «13-15»; «…T07:40» → «7-10»; «…T22:10» → «21-24»."""
    try:
        h = int(str(fecha)[11:13])
    except ValueError:
        h = 12
    return "%d-%d" % franja_rango(h)


def franjas_validas() -> dict:
    """Todas las franjas que se pueden elegir al anotar una venta tarde."""
    rangos = {franja_rango(h) for h in range(24)}
    return {f"{a}-{b}": franja_info(a, b) for a, b in sorted(rangos)}


def por_franjas(ventas) -> list:
    """Suma de las ventas por franja: las 4 de siempre y las de más temprano o más tarde si hubo ventas."""
    tot = {}
    for v in ventas:
        x = tot.setdefault(franja_de(v["fecha"]), [0.0, 0])
        x[0] += v["total"]; x[1] += 1
    rangos = set(FRANJAS_BASE) | {tuple(map(int, k.split("-"))) for k in tot}
    out = []
    for a, b in sorted(rangos):
        f = franja_info(a, b)
        t, n = tot.get(f["k"], [0, 0])
        out.append({**f, "total": round(t, 2), "ventas": n})
    return out


def fecha_registro(dia: str | None, franja: str | None = None) -> str:
    """Fecha y hora para guardar algo hecho otro día (ventas que no se alcanzaron a registrar).
    Vacío = ahora. Con «2026-12-22» = ese día a la hora actual. Nunca un día futuro."""
    if not dia:
        return ahora()
    try:
        d = dt.date.fromisoformat(str(dia)[:10])
    except ValueError:
        raise ValueError("La fecha no es válida")
    if d > dt.date.today():
        raise ValueError("No se puede registrar en un día que todavía no llega")
    return f"{d.isoformat()}T{dt.datetime.now():%H:%M:%S}"


def fecha_con_franja(dia: str | None, franja: str | None) -> str:
    """Fecha de una venta que se anota tarde: el día (hoy si viene vacío) a la hora de la franja elegida.
    Sin franja, como siempre (ahora, o ese día a la hora actual)."""
    if not franja:
        return fecha_registro(dia)
    f = franjas_validas().get(str(franja))
    if not f:
        raise ValueError("Esa franja no existe")
    d = dt.date.fromisoformat(str(dia)[:10]) if dia else dt.date.today()
    if d > dt.date.today():
        raise ValueError("No se puede registrar en un día que todavía no llega")
    if d == dt.date.today() and dt.datetime.now().hour < f["desde"]:
        raise ValueError(f"La franja de {f['etiqueta']} todavía no llega hoy")
    return f"{d.isoformat()}T{f['hora']}"


def normalizar(s: str) -> str:
    """Minúsculas y sin tildes, para buscar sin importar cómo se escriba."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _palabra_en(t: str, texto: str) -> bool:
    """La palabra buscada aparece al inicio de una palabra del texto («blind» → «blindado»).
    Si termina en número, el número debe estar completo: «17» no encuentra «170» ni «a17»."""
    fin = r"(?![0-9])" if t[-1:].isdigit() else ""
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + fin, texto) is not None


def coincidencia(tokens: list, general: str, refs=()) -> int:
    """¿El producto sirve para lo buscado? Lo que no está en el tipo (o código, categoría…) debe estar
    junto en UNA misma referencia: «vidrio 17 pro» no encuentra un vidrio para «iPhone 11 Pro, iPhone 17».
    → 0 no coincide, 1 coincide (p. ej. «17 Pro Max»), 2 la referencia es justo lo buscado («17 Pro»)."""
    if not tokens:
        return 1
    g = normalizar(general)
    faltan = [t for t in tokens if not _palabra_en(t, g)]
    if not faltan:
        return 1
    mejor = 0
    for r in refs:
        r = normalizar(r)
        if all(_palabra_en(t, r) for t in faltan):
            palabras = re.findall(r"[a-z0-9]+", r)
            exacta = all(any(w.startswith(t) for t in faltan) for w in palabras if w not in ("iphone", "samsung", "galaxy"))
            mejor = max(mejor, 2 if exacta else 1)
    return mejor


def partes_nombre(nombre: str):
    """«Vidrio · iPhone 11 Pro, iPhone 12» → («Vidrio», [«iPhone 11 Pro», «iPhone 12»])."""
    nombre = str(nombre or "")
    for sep in (" · ", " / "):
        if sep in nombre:
            tipo, resto = nombre.split(sep, 1)
            return tipo, [r.strip() for r in re.split(r",| / ", resto) if r.strip()]
    return nombre, []


def venta_coincide(q: str, v: dict) -> bool:
    """Buscar una venta: por número (#12), por fecha (2026-12-20) o por lo vendido, nota y forma de pago,
    con la misma regla de referencias que el inventario."""
    q = q.strip()
    if q.lstrip("#") == str(v["id"]) or (q[:1].isdigit() and "-" in q and v["fecha"].startswith(q)):
        return True
    tokens = normalizar(q).split()
    extra = f"{v.get('metodo_pago') or ''} {v.get('nota') or ''}"
    if coincidencia(tokens, extra):
        return True
    for i in v["items"]:
        tipo, refs = partes_nombre(i["nombre"])
        if coincidencia(tokens, f"{tipo} {extra}", refs):
            return True
    return False


def limpiar_ubicacion(texto) -> str:
    """«b 2» → «B2» · «#1 a1» → «#1-A1». Vacío si no hay. ValueError si no tiene el formato."""
    ubic = re.sub(r"\s+", "", str(texto or "")).upper()
    if not ubic:
        return ""
    # mesa: «B2» · vitrina: «#1-A1» (vitrina 1, columna A, piso 1)
    m = re.fullmatch(r"(?:#?(\d{1,3})-?)?([A-Z]{1,2}\d{1,3})", ubic)
    if not m or (m.group(1) and int(m.group(1)) == 0):
        raise ValueError("Ubicación: letra de la columna + número del piso (ej.: B2). En vitrina: #1-A1")
    return (f"#{int(m.group(1))}-" if m.group(1) else "") + m.group(2)


def foto_jpeg(dato) -> bytes | None:
    """Foto que llega de la pantalla (data URL / base64) o en bytes → bytes JPEG. None si no hay. ValueError si no es JPEG."""
    if not dato:
        return None
    if isinstance(dato, (bytes, bytearray)):
        datos = bytes(dato)
    else:
        import base64
        try:
            datos = base64.b64decode(str(dato).split(",")[-1], validate=False)
        except ValueError:
            raise ValueError("La foto no se pudo leer")
    if not datos.startswith(b"\xff\xd8"):
        raise ValueError("La foto debe ser JPEG")
    return datos


def quedan_txt(n: int) -> str:
    """«solo queda 1», «solo quedan 3», «ya no queda ninguno»."""
    return "ya no queda ninguno" if n < 1 else "solo queda 1" if n == 1 else f"solo quedan {n}"


def nombre_completo(tipo: str, refs: list) -> str:
    return f"{tipo} · {', '.join(refs)}" if refs else tipo


def conectar() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def conectar_rapido() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(RAPIDO_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def filas(cur) -> list:
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------- periodos
def rango_periodo(periodo: str, ref: str | None):
    """Devuelve (desde, hasta, etiqueta, granularidad) para día/mes/trimestre/año."""
    d = dt.date.fromisoformat(ref) if ref else dt.date.today()
    if periodo == "dia":
        ini, fin = d, d + dt.timedelta(days=1)
        etiqueta, gran = d.strftime("%d/%m/%Y"), "hora"
    elif periodo == "semana":   # de lunes a domingo
        ini = d - dt.timedelta(days=d.weekday())
        fin = ini + dt.timedelta(days=7)
        u = fin - dt.timedelta(days=1)
        etiqueta = (f"Semana del {ini.day} al {u.day} de {MESES[u.month - 1].lower()} {u.year}" if ini.month == u.month
                    else f"Semana del {ini.day} de {MESES[ini.month - 1].lower()} al {u.day} de {MESES[u.month - 1].lower()} {u.year}")
        gran = "dia"
    elif periodo == "mes":
        ini = d.replace(day=1)
        fin = (ini + dt.timedelta(days=32)).replace(day=1)
        etiqueta, gran = f"{MESES[d.month - 1]} {d.year}", "dia"
    elif periodo == "trimestre":
        q = (d.month - 1) // 3
        ini = dt.date(d.year, q * 3 + 1, 1)
        fin = dt.date(d.year + (1 if q == 3 else 0), 1 if q == 3 else q * 3 + 4, 1)
        etiqueta, gran = f"T{q + 1} {d.year}", "mes"
    elif periodo == "anio":
        ini, fin = dt.date(d.year, 1, 1), dt.date(d.year + 1, 1, 1)
        etiqueta, gran = str(d.year), "mes"
    else:
        raise ValueError("Periodo inválido")
    return ini.isoformat(), fin.isoformat(), etiqueta, gran


DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
META_INICIAL = 14_000_000   # meta mensual de facturación si todavía no se ha puesto otra
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
         "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


# ---------------------------------------------------------------- API para la UI
def _version_tuple(v: str):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


class Api:
    escritura = threading.RLock()   # ver una_escritura_a_la_vez

    def __init__(self):
        with conectar() as con:
            nueva_version = not con.execute("SELECT 1 FROM sqlite_master WHERE name='dispositivos'").fetchone()
            hay_datos = con.execute("SELECT 1 FROM sqlite_master WHERE name='productos'").fetchone()
        if nueva_version and hay_datos:
            self._respaldar("antes-de-celulares")   # primera vez con celulares: copia de todo antes de cambiar la base
        with conectar() as con:
            con.executescript(ESQUEMA)
            con.executescript(ESQUEMA_APARTADOS)
            con.executescript(ESQUEMA_EXTRA)
            con.executescript(ESQUEMA_DEUDAS)
            con.executescript(ESQUEMA_CELULARES)
            con.executescript(ESQUEMA_CAJA)
            if "sobrante_cuenta" not in [r["name"] for r in con.execute("PRAGMA table_info(dia_caja)")]:   # creada en 1.8.3
                con.execute("ALTER TABLE dia_caja ADD COLUMN sobrante_cuenta REAL NOT NULL DEFAULT 0")
            for tabla, col in COLUMNAS_DISPOSITIVO.items():
                if col.split()[0] not in [r["name"] for r in con.execute(f"PRAGMA table_info({tabla})")]:
                    con.execute(f"ALTER TABLE {tabla} ADD COLUMN {col}")
            if "quien" not in [r["name"] for r in con.execute("PRAGMA table_info(actividad)")]:
                con.execute("ALTER TABLE actividad ADD COLUMN quien TEXT DEFAULT ''")
            # migración: bases creadas antes de existir las fotos
            cols = [r["name"] for r in con.execute("PRAGMA table_info(productos)")]
            if "foto" not in cols:
                con.execute("ALTER TABLE productos ADD COLUMN foto TEXT")
            if "tipo_id" not in cols:
                con.execute("ALTER TABLE productos ADD COLUMN tipo_id INTEGER")
            vcols = [r["name"] for r in con.execute("PRAGMA table_info(ventas)")]
            if "metodo_pago" not in vcols:
                con.execute("ALTER TABLE ventas ADD COLUMN metodo_pago TEXT DEFAULT 'Efectivo'")
            if "comprobante" not in vcols:
                con.execute("ALTER TABLE ventas ADD COLUMN comprobante TEXT")
            if "descuento" not in vcols:
                con.execute("ALTER TABLE ventas ADD COLUMN descuento REAL NOT NULL DEFAULT 0")
            if "precio_unit" not in [r["name"] for r in con.execute("PRAGMA table_info(entradas)")]:
                # precio de venta vigente al registrar (para el margen histórico); antes no se guardaba
                con.execute("ALTER TABLE entradas ADD COLUMN precio_unit REAL")
            if "icono" not in [r["name"] for r in con.execute("PRAGMA table_info(tipos)")]:
                con.execute("ALTER TABLE tipos ADD COLUMN icono TEXT DEFAULT ''")
            if "ubicacion" not in cols:
                con.execute("ALTER TABLE productos ADD COLUMN ubicacion TEXT DEFAULT ''")
            if "rapido_id" not in vcols:
                # venta que vino del modo rápido (evita pasarla dos veces)
                con.execute("ALTER TABLE ventas ADD COLUMN rapido_id INTEGER")
            # migración: productos sin tipo → el tipo es su nombre; productos sin código → código automático
            for p in con.execute("SELECT id, nombre, categoria FROM productos WHERE tipo_id IS NULL").fetchall():
                con.execute("UPDATE productos SET tipo_id=? WHERE id=?",
                            (self._tipo_id(con, p["nombre"], p["categoria"]), p["id"]))
            for p in con.execute("SELECT id, nombre FROM productos WHERE activo=1 AND (codigo IS NULL OR codigo='')").fetchall():
                con.execute("UPDATE productos SET codigo=? WHERE id=?", (self._nuevo_codigo(con, p["nombre"]), p["id"]))
        with conectar_rapido() as rc:
            rc.executescript(ESQUEMA_RAPIDO)
            rc.executescript(ESQUEMA_APARTADOS)
            rcols = [r["name"] for r in rc.execute("PRAGMA table_info(productos)")]
            if "tipo" not in rcols:   # lo que detecta el corrector, para pasarlo fácil al inventario
                rc.execute("ALTER TABLE productos ADD COLUMN tipo TEXT")
                rc.execute("ALTER TABLE productos ADD COLUMN refs TEXT")
            if "comprobante" not in [r["name"] for r in rc.execute("PRAGMA table_info(ventas)")]:
                rc.execute("ALTER TABLE ventas ADD COLUMN comprobante TEXT")
            if "costo" not in rcols:   # precio del proveedor (opcional): se usa al pasarlo al inventario
                rc.execute("ALTER TABLE productos ADD COLUMN costo REAL")
            if "dispositivo_id" not in [r["name"] for r in rc.execute("PRAGMA table_info(ventas)")]:
                rc.execute("ALTER TABLE ventas ADD COLUMN dispositivo_id INTEGER")   # celular que la hizo (vacío = PC)
            if "descontado_id" not in [r["name"] for r in rc.execute("PRAGMA table_info(venta_items)")]:
                # producto del inventario al que ya se le descontó el stock de esta línea (al vender en Rápido)
                rc.execute("ALTER TABLE venta_items ADD COLUMN descontado_id INTEGER")
        FOTOS_DIR.mkdir(parents=True, exist_ok=True)
        self.cambios = 0          # sube cada vez que el celular cambia algo; la UI lo consulta
        self.cambios_ventas = 0   # sube con cada venta nueva o anulada; el celular lo consulta
        self.puerto = None
        self._url_update = None
        self.pedido = None        # comprobante que la PC está esperando: el celular abierto lo muestra como aviso
        self.token = self._leer_token()
        self.puerto_https = None
        self.remoto = {"instalado": False, "conectado": False, "nombre": "", "ips": [], "https_activo": False, "error": ""}
        self._codigos = {}        # códigos de emparejar vigentes: {«123456»: {nombre, rol, vence}}
        self._emparejados = {}    # código → id del celular que lo usó (el panel lo muestra al instante)
        self._despierto = energia.Despierto()   # main() lo inicia: enchufado, el PC no se duerme

    def _leer_token(self) -> str:
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["token"]
        except (OSError, ValueError, KeyError):
            token = secrets.token_urlsafe(12)
            CONFIG_PATH.write_text(json.dumps({**self._config(), "token": token}), encoding="utf-8")  # conserva las preferencias
            return token

    def abrir_repositorio(self):
        """«Acerca de»: abre la página del proyecto en el navegador (solo esa dirección)."""
        import webbrowser
        if GITHUB_REPO:
            webbrowser.open(f"https://github.com/{GITHUB_REPO}")
        return {"ok": bool(GITHUB_REPO)}

    # ---------- preferencias de la interfaz (tema, avisos ocultos)
    # La ventana borra su memoria (localStorage) al cerrarse, así que se guardan en config.json.
    PREFERENCIAS = {"tema": ("light", "dark", "claro", "oscuro", "medianoche", "grafito", "arena", "menta"),
                    "r-pend-oculto": None, "menu_plegado": (True,)}

    def _config(self) -> dict:
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def preferencias(self):
        prefs = self._config().get("prefs")
        return {k: v for k, v in prefs.items() if k in self.PREFERENCIAS} if isinstance(prefs, dict) else {}

    def guardar_preferencia(self, clave: str, valor=None):
        if clave not in self.PREFERENCIAS:
            return {"ok": False, "error": "Preferencia desconocida"}
        permitidos = self.PREFERENCIAS[clave]
        if valor is not None and permitidos and valor not in permitidos:
            return {"ok": False, "error": "Valor inválido"}
        if valor is not None and not permitidos and not isinstance(valor, (int, float, str)):
            return {"ok": False, "error": "Valor inválido"}
        cfg = self._config()
        prefs = cfg.get("prefs") if isinstance(cfg.get("prefs"), dict) else {}
        if valor is None:
            prefs.pop(clave, None)
        else:
            prefs[clave] = valor
        cfg["prefs"] = prefs
        cfg.setdefault("token", self.token)
        CONFIG_PATH.write_text(json.dumps(cfg), encoding="utf-8")
        return {"ok": True}

    def iniciar_servidor(self, esperar_puerto: float = 0):
        # si el puerto está ocupado (la app anterior se está cerrando) se espera: cambiarlo deja a los celulares sin el PC
        self.puerto = servidor.iniciar(self, FOTOS_DIR, Path(recurso("ui")), self.token, esperar=esperar_puerto)
        if self.puerto:   # Tailscale tarda: se revisa aparte para no demorar la ventana
            threading.Thread(target=self.revisar_remoto, daemon=True).start()

    # ---------- celular / fotos
    def ping(self):
        return self.cambios

    def info_movil(self, pid: int | None = None, comprobante: str | None = None):
        """QR para abrir la página del celular emparejado. Con `pid`, el QR abre directo la foto de ese producto;
        con `comprobante` («rapido-5» o «principal-12»), la foto del comprobante de esa venta.
        El celular tiene que estar emparejado (su llave queda guardada en él: el QR no la lleva)."""
        if not self.puerto:
            return {"ok": False, "error": "No se pudo abrir el servidor (puertos ocupados)"}
        url = f"http://{servidor.ip_local()}:{self.puerto}/m"
        if pid:
            url += f"#foto={int(pid)}"
        elif comprobante and re.fullmatch(r"(rapido|principal)-\d+", str(comprobante)):
            url += f"#comp={comprobante}"
        qr = segno.make(url, error="m").svg_inline(scale=5, border=2, dark="#000000", light="#ffffff")
        return {"ok": True, "url": url, "qr": qr,
                "base": f"http://127.0.0.1:{self.puerto}", "token": self.token}

    def guardar_foto(self, pid: int, datos: bytes):
        if not datos.startswith(b"\xff\xd8"):
            return {"ok": False, "error": "La imagen debe ser JPEG"}
        with conectar() as con:
            prod = con.execute("SELECT foto FROM productos WHERE id=? AND activo=1", (int(pid),)).fetchone()
            if not prod:
                return {"ok": False, "error": "Producto no encontrado"}
            nombre = f"{int(pid)}_{uuid.uuid4().hex[:8]}.jpg"
            (FOTOS_DIR / nombre).write_bytes(datos)
            con.execute("UPDATE productos SET foto=?, actualizado=? WHERE id=?", (nombre, ahora(), int(pid)))
            if prod["foto"]:
                (FOTOS_DIR / prod["foto"]).unlink(missing_ok=True)
        self.cambios += 1
        return {"ok": True, "foto": nombre}

    # ---------- actualizaciones (GitHub Releases)
    def version(self):
        return VERSION

    def buscar_actualizacion(self):
        if not GITHUB_REPO:
            return {"hay": False}
        try:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                headers={"User-Agent": "Inventario-app", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=6) as r:
                d = json.load(r)
            exe = next((a for a in d.get("assets", []) if a["name"].lower().endswith(".exe")), None)
            nueva = _version_tuple(d["tag_name"]) > _version_tuple(VERSION)
            if exe and nueva and exe["browser_download_url"].startswith("https://github.com/"):
                self._url_update = exe["browser_download_url"]
                return {"hay": True, "version": d["tag_name"], "notas": d.get("body") or ""}
        except Exception:
            pass  # sin internet o sin releases: se ignora en silencio
        return {"hay": False}

    def instalar_actualizacion(self):
        if not self._url_update or not getattr(sys, "frozen", False):
            return {"ok": False, "error": "La actualización automática solo funciona en el .exe"}
        exe = Path(sys.executable).resolve()
        nuevo = exe.with_name("Inventario_nuevo.exe")
        try:
            req = urllib.request.Request(self._url_update, headers={"User-Agent": "Inventario-app"})
            with urllib.request.urlopen(req, timeout=60) as r, open(nuevo, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            if nuevo.stat().st_size < 1_000_000:
                raise OSError("Descarga incompleta")
        except Exception as e:
            nuevo.unlink(missing_ok=True)
            return {"ok": False, "error": f"No se pudo descargar: {e}"}
        bat = exe.with_name("actualizar.bat")
        # el .exe de un solo archivo tiene dos procesos: el lanzador (padre) sigue vivo unos segundos
        # limpiando su carpeta temporal, y mientras tanto Windows no deja reemplazar el archivo
        bat.write_text(script_actualizacion(nuevo, exe, os.getppid() if os.name == "nt" else os.getpid()),
                       encoding="mbcs" if os.name == "nt" else "utf-8")
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        CREATE_NO_WINDOW, NEW_GROUP = 0x08000000, 0x00000200  # sin ventana negra; sobrevive al cierre de la app
        subprocess.Popen(["cmd", "/c", str(bat)], env=env, creationflags=CREATE_NO_WINDOW | NEW_GROUP,
                         close_fds=True, cwd=str(exe.parent))
        threading.Timer(0.8, lambda: os._exit(0)).start()
        return {"ok": True}

    # ---------- productos
    # Un producto = un TIPO ("Vidrio antiespía") + las REFERENCIAS que le sirven (A12, G22…),
    # con su propio stock y precio. productos.nombre guarda el nombre del tipo (sincronizado).
    def _productos_con_refs(self, con, where: str = "p.activo = 1", args=()):
        prods = filas(con.execute(
            f"""SELECT p.*, t.nombre AS tipo, t.categoria AS tipo_categoria, COALESCE(t.icono,'') AS icono
                FROM productos p LEFT JOIN tipos t ON t.id = p.tipo_id
                WHERE {where}""", args))
        refs = {}
        for r in con.execute(
                """SELECT pr.producto_id, r.nombre FROM producto_refs pr
                   JOIN referencias r ON r.id = pr.referencia_id ORDER BY r.nombre COLLATE NOCASE"""):
            refs.setdefault(r["producto_id"], []).append(r["nombre"])
        for p in prods:
            p["tipo"] = p["tipo"] or p["nombre"]
            p["categoria"] = p["tipo_categoria"] or p["categoria"] or ""
            p["refs"] = refs.get(p["id"], [])
            p["nombre_completo"] = nombre_completo(p["tipo"], p["refs"])
        return prods

    def listar_productos(self, q: str = ""):
        """Búsqueda por palabras: todas deben aparecer en tipo, referencias, categoría o código
        (sin importar mayúsculas ni tildes). Ej.: «vidrio a12»."""
        tokens = normalizar(q).split()
        with conectar() as con:
            prods = self._productos_con_refs(con)
        if tokens:
            def coincide(p):
                ubic = normalizar(p.get("ubicacion") or "")
                # la ubicación cuenta solo si se escribe completa (b2, #1, #1-a1), para no mezclarla con referencias (a12)
                partes = {ubic, *ubic.split("-")} if ubic else set()
                resto = [t for t in tokens if t not in partes]
                return coincidencia(resto, " ".join([p["tipo"], p["categoria"], p["codigo"] or ""]), p["refs"])
            for p in prods:
                p["_c"] = coincide(p)
            prods = [p for p in prods if p["_c"]]
        # primero los que son justo lo buscado («17 Pro» antes que «17 Pro Max»)
        prods.sort(key=lambda p: (-p.pop("_c", 1), normalizar(p["tipo"]), normalizar(", ".join(p["refs"]))))
        return prods

    @staticmethod
    def _por_nombre(con, tabla: str, nombre: str, excluir: int = 0):
        """Fila de `tabla` con ese nombre, sin importar mayúsculas, tildes ni espacios dobles."""
        objetivo = normalizar(" ".join(nombre.split()))
        for fila in con.execute(f"SELECT * FROM {tabla} WHERE id != ?", (excluir,)):
            if normalizar(fila["nombre"]) == objetivo:
                return fila
        return None

    def _tipo_id(self, con, nombre: str, categoria: str | None = None) -> int:
        """Busca el tipo por nombre (sin distinguir mayúsculas) o lo crea."""
        nombre = " ".join(nombre.split())
        fila = self._por_nombre(con, "tipos", nombre)
        if fila:
            if categoria is not None and categoria.strip() and categoria.strip() != fila["categoria"]:
                con.execute("UPDATE tipos SET categoria=? WHERE id=?", (categoria.strip(), fila["id"]))
            return fila["id"]
        return con.execute("INSERT INTO tipos (nombre, categoria, creado) VALUES (?,?,?)",
                           (nombre, (categoria or "").strip(), ahora())).lastrowid

    def _nuevo_codigo(self, con, nombre: str) -> str:
        """Código automático: letras del nombre + 3 dígitos al azar, sin repetir. Ej.: VIDANT-482."""
        palabras = [w for w in re.sub(r"[^A-Z0-9 ]", "", normalizar(nombre).upper()).split() if w]
        prefijo = "".join(w[:3] for w in palabras[:2]) or "PRD"
        for digitos in (3, 3, 3, 3, 3, 4, 4, 5):
            codigo = f"{prefijo}-{secrets.randbelow(9 * 10 ** (digitos - 1)) + 10 ** (digitos - 1)}"
            if not con.execute("SELECT 1 FROM productos WHERE codigo=?", (codigo,)).fetchone():
                return codigo
        return f"{prefijo}-{uuid.uuid4().hex[:6].upper()}"

    def _poner_refs(self, con, pid: int, refs: list):
        con.execute("DELETE FROM producto_refs WHERE producto_id=?", (pid,))
        vistos = set()
        for r in refs or []:
            r = " ".join(str(r).split())
            if not r or normalizar(r) in vistos:
                continue
            vistos.add(normalizar(r))
            fila = self._por_nombre(con, "referencias", r)
            rid = fila["id"] if fila else con.execute("INSERT INTO referencias (nombre) VALUES (?)", (r,)).lastrowid
            con.execute("INSERT OR IGNORE INTO producto_refs (producto_id, referencia_id) VALUES (?,?)", (pid, rid))

    def _duplicado(self, con, tipo_id: int, refs: list, excluir: int = 0):
        clave = lambda lista: sorted({normalizar(" ".join(str(r).split())) for r in lista if str(r).strip()})
        objetivo = clave(refs)
        for p in self._productos_con_refs(con, "p.activo = 1 AND p.tipo_id = ? AND p.id != ?", (tipo_id, excluir)):
            if clave(p["refs"]) == objetivo:
                return p
        return None

    @staticmethod
    def _log(tipo: str, texto: str, origen: str = "", con=None):
        """Anota un cambio en la bitácora (se ve en Registros)."""
        sql = "INSERT INTO actividad (fecha, tipo, texto, origen, quien, dispositivo_id) VALUES (?,?,?,?,?,?)"
        valores = (ahora(), tipo, texto[:300], origen, quien_txt(), _did())
        if con is not None:
            con.execute(sql, valores)
        else:
            with conectar() as c:
                c.execute(sql, valores)

    def guardar_producto(self, p: dict):
        tipo = " ".join((p.get("tipo") or p.get("nombre") or "").split())
        if not tipo:
            return {"ok": False, "error": "El tipo de producto es obligatorio"}
        refs = p.get("refs")
        if isinstance(refs, str):
            refs = [r for r in refs.split(",")]
        try:
            ubic = limpiar_ubicacion(p.get("ubicacion"))
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        # al crear desde la PC el stock es obligatorio (el celular crea productos rápidos sin stock)
        if not p.get("id") and "stock" in p:
            try:
                inicial = int(str(p.get("stock")).strip())
            except ValueError:
                inicial = 0
            if inicial < 1:
                return {"ok": False, "error": "Escribe cuántas unidades hay (stock inicial)"}
        with conectar() as con:
            tid = self._tipo_id(con, tipo, p.get("categoria"))
            if "icono" in p:
                con.execute("UPDATE tipos SET icono=? WHERE id=?",
                            (re.sub(r"[^a-z0-9-]", "", str(p.get("icono") or ""))[:40], tid))
            tipo = con.execute("SELECT nombre FROM tipos WHERE id=?", (tid,)).fetchone()["nombre"]
            pid = int(p["id"]) if p.get("id") else 0
            if refs is not None:
                dup = self._duplicado(con, tid, refs, pid)
                if dup:
                    return {"ok": False, "error": f"Ya existe «{dup['nombre_completo']}» ({dup['codigo']})"}
            valores = (tid, tipo, float(p.get("costo") or 0), float(p.get("precio") or 0), int(p.get("stock_min") or 0))
            if pid:
                antes = self._productos_con_refs(con, "p.id = ?", (pid,))
                con.execute("""UPDATE productos SET tipo_id=?, nombre=?, costo=?, precio=?, stock_min=?,
                               actualizado=? WHERE id=?""", (*valores, ahora(), pid))
                if antes:
                    a = antes[0]
                    cambios = []
                    if a["tipo"] != tipo:
                        cambios.append(f"tipo «{a['tipo']}» → «{tipo}»")
                    if refs is not None and [normalizar(x) for x in a["refs"]] != [normalizar(" ".join(str(x).split())) for x in refs if str(x).strip()]:
                        cambios.append("referencias " + (", ".join(a["refs"]) or "—") + " → " + (", ".join(" ".join(str(x).split()) for x in refs if str(x).strip()) or "—"))
                    if round(a["precio"] or 0) != round(valores[3]):
                        cambios.append(f"precio {dinero_txt(a['precio'])} → {dinero_txt(valores[3])}")
                    if round(a["costo"] or 0) != round(valores[2]):
                        cambios.append(f"costo {dinero_txt(a['costo'])} → {dinero_txt(valores[2])}")
                    if (a["stock_min"] or 0) != valores[4]:
                        cambios.append(f"stock mínimo {a['stock_min'] or 0} → {valores[4]}")
                    if "ubicacion" in p and (a.get("ubicacion") or "") != ubic:
                        cambios.append(f"ubicación {a.get('ubicacion') or '—'} → {ubic or '—'}")
                    if cambios:
                        self._log("cambio", f"{a['nombre_completo']}: " + "; ".join(cambios), "inventario", con)
            else:
                pid = con.execute(
                    """INSERT INTO productos (tipo_id, nombre, costo, precio, stock_min, codigo, stock, creado, actualizado, dispositivo_id)
                       VALUES (?,?,?,?,?,?,0,?,?,?)""", (*valores, self._nuevo_codigo(con, tipo), ahora(), ahora(), _did())).lastrowid
                inicial = int(p.get("stock") or 0)
                if inicial > 0:
                    self._entrada(con, pid, inicial, valores[2], "Stock inicial")
            if refs is not None:
                self._poner_refs(con, pid, refs)
            if "ubicacion" in p:
                con.execute("UPDATE productos SET ubicacion=? WHERE id=?", (ubic, pid))
        return {"ok": True, "id": pid, "unificar": self.candidatos_unificar(pid)}

    def agregar_referencia(self, pid: int, ref: str):
        ref = " ".join((ref or "").split())
        if not ref:
            return {"ok": False, "error": "Escribe la referencia"}
        with conectar() as con:
            p = self._productos_con_refs(con, "p.id = ?", (int(pid),))
            if not p:
                return {"ok": False, "error": "Producto no encontrado"}
            nuevas = p[0]["refs"] + [ref]
            dup = self._duplicado(con, p[0]["tipo_id"], nuevas, int(pid))
            if dup:
                return {"ok": False, "error": f"Ya existe «{dup['nombre_completo']}» ({dup['codigo']})"}
            self._poner_refs(con, int(pid), nuevas)
        return {"ok": True, "unificar": self.candidatos_unificar(int(pid))}

    def quitar_referencia(self, pid: int, ref: str):
        with conectar() as con:
            p = self._productos_con_refs(con, "p.id = ?", (int(pid),))
            if not p:
                return {"ok": False, "error": "Producto no encontrado"}
            self._poner_refs(con, int(pid), [r for r in p[0]["refs"] if normalizar(r) != normalizar(ref)])
        return {"ok": True}

    def listar_referencias(self):
        with conectar() as con:
            return [r["nombre"] for r in con.execute(
                """SELECT DISTINCT r.nombre FROM referencias r JOIN producto_refs pr ON pr.referencia_id = r.id
                   JOIN productos p ON p.id = pr.producto_id AND p.activo = 1 ORDER BY r.nombre COLLATE NOCASE""")]

    # ---------- tipos de producto
    def listar_tipos(self):
        with conectar() as con:
            return filas(con.execute(
                """SELECT t.*, COUNT(p.id) AS productos, COALESCE(SUM(p.stock),0) AS stock
                   FROM tipos t LEFT JOIN productos p ON p.tipo_id = t.id AND p.activo = 1
                   GROUP BY t.id ORDER BY t.categoria COLLATE NOCASE, t.nombre COLLATE NOCASE"""))

    def guardar_tipo(self, t: dict):
        nombre = " ".join((t.get("nombre") or "").split())
        if not nombre:
            return {"ok": False, "error": "Escribe el nombre del tipo"}
        categoria = (t.get("categoria") or "").strip()
        icono = re.sub(r"[^a-z0-9-]", "", str(t.get("icono") or ""))[:40]
        with conectar() as con:
            otro = self._por_nombre(con, "tipos", nombre, int(t.get("id") or 0))
            if otro:
                return {"ok": False, "error": f"Ya existe el tipo «{otro['nombre']}»"}
            if t.get("id"):
                if "categoria" not in t:  # el formulario ya no pide categoría: se conserva la que había
                    categoria = con.execute("SELECT categoria FROM tipos WHERE id=?", (int(t["id"]),)).fetchone()["categoria"] or ""
                con.execute("UPDATE tipos SET nombre=?, categoria=?, icono=? WHERE id=?", (nombre, categoria, icono, int(t["id"])))
                con.execute("UPDATE productos SET nombre=?, actualizado=? WHERE tipo_id=?", (nombre, ahora(), int(t["id"])))
                tid = int(t["id"])
            else:
                tid = con.execute("INSERT INTO tipos (nombre, categoria, icono, creado) VALUES (?,?,?,?)",
                                  (nombre, categoria, icono, ahora())).lastrowid
        return {"ok": True, "id": tid}

    def eliminar_tipo(self, tid: int):
        with conectar() as con:
            if con.execute("SELECT 1 FROM productos WHERE tipo_id=? AND activo=1", (int(tid),)).fetchone():
                return {"ok": False, "error": "Este tipo todavía tiene productos"}
            con.execute("DELETE FROM tipos WHERE id=?", (int(tid),))
        return {"ok": True}

    def eliminar_producto(self, pid: int):
        with conectar() as con:
            if con.execute("""SELECT 1 FROM apartados a JOIN apartado_items i ON i.apartado_id = a.id
                              WHERE a.estado = 'pendiente' AND i.producto_id = ? LIMIT 1""", (int(pid),)).fetchone():
                return {"ok": False, "error": "Tiene un apartado pendiente: entrégalo o cancélalo primero"}
            # Se archiva (no se borra) para no romper el historial de ventas.
            n = con.execute("SELECT nombre FROM productos WHERE id=?", (int(pid),)).fetchone()
            if n:
                nc = self._productos_con_refs(con, "p.id = ?", (int(pid),))
                self._log("eliminado", f"Se eliminó «{nc[0]['nombre_completo'] if nc else n['nombre']}» del inventario", "inventario", con)
            con.execute("UPDATE productos SET activo=0, codigo=NULL, actualizado=? WHERE id=?",
                        (ahora(), int(pid)))
        return {"ok": True}

    def _entrada(self, con, pid, cantidad, costo, nota, fecha=None):
        precio = con.execute("SELECT precio FROM productos WHERE id=?", (pid,)).fetchone()["precio"]
        eid = con.execute("INSERT INTO entradas (producto_id, cantidad, costo_unit, precio_unit, nota, fecha) VALUES (?,?,?,?,?,?)",
                          (pid, cantidad, costo, precio, nota, fecha or ahora())).lastrowid
        con.execute("UPDATE productos SET stock = stock + ?, actualizado=? WHERE id=?",
                    (cantidad, ahora(), pid))
        return eid

    @una_escritura_a_la_vez
    def entrada_stock(self, pid: int, cantidad: int, costo=None, nota: str = "", fecha: str = ""):
        """Entra (o sale, si es negativa) mercancía. Con `fecha` queda registrada ese día pasado."""
        try:
            cantidad = int(cantidad or 0)
        except (TypeError, ValueError):
            return {"ok": False, "error": "La cantidad debe ser un número entero"}
        if abs(cantidad) > 10000:
            return {"ok": False, "error": "Esa cantidad es demasiado grande: revísala"}
        try:
            cuando = fecha_registro(fecha) if fecha else None
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        if cantidad == 0:
            return {"ok": False, "error": "La cantidad no puede ser 0"}
        with conectar() as con:
            prod = con.execute("SELECT * FROM productos WHERE id=?", (int(pid),)).fetchone()
            if not prod:
                return {"ok": False, "error": "Producto no encontrado"}
            if prod["stock"] + cantidad < 0:
                return {"ok": False, "error": "El ajuste dejaría el stock en negativo"}
            try:
                costo = float(costo) if costo not in (None, "") else prod["costo"]
            except (TypeError, ValueError):
                return {"ok": False, "error": "El costo debe ser un número"}
            if costo < 0:
                return {"ok": False, "error": "El costo no puede ser negativo"}
            self._entrada(con, prod["id"], cantidad, costo, nota or ("Ajuste" if cantidad < 0 else "Entrada"), cuando)
            if cantidad > 0 and costo != prod["costo"]:
                con.execute("UPDATE productos SET costo=? WHERE id=?", (costo, prod["id"]))
        return {"ok": True}

    def listar_entradas(self, limite: int = 50):
        with conectar() as con:
            return filas(con.execute(
                """SELECT e.*, p.nombre FROM entradas e JOIN productos p ON p.id = e.producto_id
                   ORDER BY e.id DESC LIMIT ?""", (int(limite),)))

    # ---------- ventas
    @una_escritura_a_la_vez
    def registrar_venta(self, items: list, nota: str = "", metodo: str = "", descuento: float = 0, fecha: str = ""):
        """Una venta puede tener varios productos (un "pack"): 1 vidrio + 1 estuche + 1 cargador.
        Con `fecha` queda en ese día (ventas de un día pasado registradas desde Rápido)."""
        try:
            cuando = fecha_registro(fecha)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        if not items:
            return {"ok": False, "error": "La venta no tiene productos"}
        metodo = " ".join(str(metodo or "").split())
        if not metodo:
            return {"ok": False, "error": "Elige el método de pago"}
        with conectar() as con:
            total = costo_total = 0.0
            lineas = []
            for it in items:
                prod = con.execute("SELECT * FROM productos WHERE id=? AND activo=1",
                                   (int(it["id"]),)).fetchone()
                cant = int(it.get("cantidad") or 0)
                if not prod or cant <= 0:
                    return {"ok": False, "error": "Hay un producto inválido en la venta"}
                nom = self._productos_con_refs(con, "p.id = ?", (prod["id"],))[0]["nombre_completo"]
                if prod["stock"] < cant:
                    return {"ok": False, "error": f"Stock insuficiente de «{nom}» ({quedan_txt(prod['stock'])})"}
                precio = float(it.get("precio", prod["precio"]))
                lineas.append((prod, cant, precio, nom))
                total += precio * cant
                costo_total += prod["costo"] * cant
            try:
                descuento = round(float(descuento or 0), 2)
            except (TypeError, ValueError):
                return {"ok": False, "error": "El descuento no es un número válido"}
            if descuento < 0 or descuento >= total:
                return {"ok": False, "error": "El descuento debe ser menor que el total de la venta"}
            total -= descuento  # el total guardado ya es lo que pagó el cliente (la ganancia baja igual)
            cur = con.execute("INSERT INTO ventas (fecha, total, costo, nota, metodo_pago, descuento, dispositivo_id) VALUES (?,?,?,?,?,?,?)",
                              (cuando, round(total, 2), round(costo_total, 2), nota or "", metodo, descuento, _did()))
            vid = cur.lastrowid
            for prod, cant, precio, nom in lineas:
                con.execute("""INSERT INTO venta_items (venta_id, producto_id, nombre, cantidad,
                               precio_unit, costo_unit, subtotal) VALUES (?,?,?,?,?,?,?)""",
                            (vid, prod["id"], nom, cant, precio, prod["costo"], round(precio * cant, 2)))
                con.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?",
                            (cant, ahora(), prod["id"]))
        self.cambios_ventas += 1
        return {"ok": True, "id": vid, "total": round(total, 2)}

    def guardar_comprobante(self, vid: int, datos: bytes, desde_rapido: bool = False):
        """Foto de la captura de la transferencia, tomada desde el celular."""
        if not datos.startswith(b"\xff\xd8"):
            return {"ok": False, "error": "La imagen debe ser JPEG"}
        with conectar() as con:
            v = con.execute("SELECT comprobante FROM ventas WHERE id=?", (int(vid),)).fetchone()
            if not v:
                return {"ok": False, "error": "Venta no encontrada"}
            nombre = f"venta{int(vid)}_{uuid.uuid4().hex[:8]}.jpg"
            (FOTOS_DIR / nombre).write_bytes(datos)
            con.execute("UPDATE ventas SET comprobante=? WHERE id=?", (nombre, int(vid)))
            if v["comprobante"]:
                (FOTOS_DIR / v["comprobante"]).unlink(missing_ok=True)
            if not desde_rapido:
                self._log("comprobante", f"Se subió el comprobante de la venta #{int(vid)}" + (" (reemplazó el anterior)" if v["comprobante"] else ""), "ventas", con)
        self._pedido_listo("principal", vid)
        self.cambios += 1
        return {"ok": True, "comprobante": nombre}

    def rapido_guardar_comprobante(self, vid: int, datos: bytes):
        """Comprobante de una venta rápida. Si la venta ya pasó al inventario, también se le pone allí."""
        if not datos.startswith(b"\xff\xd8"):
            return {"ok": False, "error": "La imagen debe ser JPEG"}
        with conectar_rapido() as rc:
            v = rc.execute("SELECT comprobante, principal_id FROM ventas WHERE id=?", (int(vid),)).fetchone()
            if not v:
                return {"ok": False, "error": "Venta no encontrada"}
            nombre = f"rventa{int(vid)}_{uuid.uuid4().hex[:8]}.jpg"
            (FOTOS_DIR / nombre).write_bytes(datos)
            rc.execute("UPDATE ventas SET comprobante=? WHERE id=?", (nombre, int(vid)))
            if v["comprobante"]:
                (FOTOS_DIR / v["comprobante"]).unlink(missing_ok=True)
        self._log("comprobante", f"Se subió el comprobante de la venta rápida #{int(vid)}" + (" (reemplazó el anterior)" if v["comprobante"] else ""), "rapido")
        if v["principal_id"]:
            self.guardar_comprobante(v["principal_id"], datos, desde_rapido=True)
        self._pedido_listo("rapido", vid)
        self.cambios += 1
        self.cambios_ventas += 1
        return {"ok": True, "comprobante": nombre}

    def pedir_comprobante(self, origen: str, vid: int):
        """La PC muestra «¿foto del comprobante?»: el celular que tenga la app abierta recibe el aviso."""
        origen = "rapido" if origen == "rapido" else "principal"
        if origen == "rapido":
            with conectar_rapido() as rc:
                v = rc.execute("SELECT id, total, metodo_pago FROM ventas WHERE id=?", (int(vid),)).fetchone()
        else:
            with conectar() as con:
                v = con.execute("SELECT id, total, metodo_pago FROM ventas WHERE id=?", (int(vid),)).fetchone()
        if not v:
            return {"ok": False, "error": "Venta no encontrada"}
        self.pedido = {"origen": origen, "id": v["id"], "total": v["total"], "metodo": v["metodo_pago"] or "",
                       "clave": f"{origen}-{v['id']}", "n": secrets.token_hex(4)}
        return {"ok": True, **self.pedido}

    def cancelar_pedido(self):
        self.pedido = None
        return {"ok": True}

    def estado_pedido(self):
        return self.pedido

    def _pedido_listo(self, origen, vid):
        if self.pedido and self.pedido["origen"] == origen and self.pedido["id"] == int(vid):
            self.pedido = None

    def ventas_para_movil(self, limite: int = 40):
        """Ventas recientes de la PC y de Rápido (las rápidas ya pasadas salen una sola vez, como de la PC)."""
        nombres = self._nombres_celulares()
        quien = lambda v: f"{nombres.get(v.get('dispositivo_id'), 'Celular')} (celular)" if v.get("dispositivo_id") else "PC"
        lista = [{"origen": "principal", "clave": f"principal-{v['id']}", "id": v["id"], "fecha": v["fecha"], "total": v["total"],
                  "metodo": v.get("metodo_pago") or "Efectivo", "nota": v["nota"], "anulada": v["anulada"],
                  "comprobante": v.get("comprobante"), "items": [f'{i["cantidad"]}× {i["nombre"]}' for i in v["items"]], "quien": quien(v)}
                 for v in self.listar_ventas("", limite)]
        with conectar_rapido() as rc:
            rapidas = self._r_ventas(rc, "principal_id IS NULL", (), limite)
        lista += [{"origen": "rapido", "clave": f"rapido-{v['id']}", "id": v["id"], "fecha": v["fecha"], "total": v["total"],
                   "metodo": v["metodo_pago"], "nota": v["nota"], "anulada": v["anulada"], "comprobante": v["comprobante"],
                   "items": [f'{i["cantidad"]}× {i["nombre"]}' for i in v["items"]], "quien": quien(v)} for v in rapidas]
        lista.sort(key=lambda v: v["fecha"], reverse=True)
        return {"version": self.cambios_ventas, "ventas": lista[:limite], "pedido": self.pedido}

    def metodos_pago(self):
        """Métodos fijos + los "otros" que ya se hayan usado (para autocompletar)."""
        fijos = ["Efectivo", "Nequi", "Nu", "Bancolombia"]
        with conectar() as con:
            otros = [r[0] for r in con.execute(
                "SELECT DISTINCT metodo_pago FROM ventas WHERE metodo_pago IS NOT NULL AND metodo_pago != ''")]
        return {"fijos": fijos, "otros": sorted({o for o in otros if o not in fijos}, key=str.lower)}

    @una_escritura_a_la_vez
    def anular_venta(self, vid: int):
        self.cambios_ventas += 1
        with conectar() as con:
            v = con.execute("SELECT * FROM ventas WHERE id=?", (int(vid),)).fetchone()
            if not v or v["anulada"]:
                return {"ok": False, "error": "La venta no existe o ya está anulada"}
            for it in con.execute("SELECT * FROM venta_items WHERE venta_id=?", (v["id"],)).fetchall():
                con.execute("UPDATE productos SET stock = stock + ? WHERE id=?", (it["cantidad"], it["producto_id"]))
            con.execute("UPDATE ventas SET anulada=1 WHERE id=?", (v["id"],))
            self._log("anulada", f"Se anuló la venta #{v['id']} de {dinero_txt(v['total'])} (del {v['fecha'][:10]}); el stock volvió", "ventas", con)
        return {"ok": True}

    def listar_ventas(self, q: str = "", limite: int = 200):
        q = (q or "").strip()
        with conectar() as con:
            ventas = filas(con.execute("SELECT * FROM ventas ORDER BY id DESC LIMIT ?", (5000 if q else int(limite),)))
            for v in ventas:
                v["items"] = filas(con.execute("SELECT nombre, cantidad, precio_unit, subtotal FROM venta_items WHERE venta_id=?", (v["id"],)))
        if q:
            ventas = [v for v in ventas if venta_coincide(q, v)][:int(limite)]
        return ventas

    # ---------- reportes
    def resumen(self, periodo: str = "dia", ref: str | None = None, con_rapido: bool = True):
        desde, hasta, etiqueta, gran = rango_periodo(periodo, ref)
        fmt = {"hora": "%H", "dia": "%Y-%m-%d", "mes": "%m"}[gran]
        with conectar() as con:
            tot = dict(con.execute(
                """SELECT COUNT(*) AS ventas, COALESCE(SUM(total),0) AS total, COALESCE(SUM(costo),0) AS costo,
                          COALESCE(SUM(descuento),0) AS descuentos
                   FROM ventas WHERE anulada=0 AND fecha >= ? AND fecha < ?""", (desde, hasta)).fetchone())
            unidades = con.execute(
                """SELECT COALESCE(SUM(i.cantidad),0) FROM venta_items i JOIN ventas v ON v.id=i.venta_id
                   WHERE v.anulada=0 AND v.fecha >= ? AND v.fecha < ?""", (desde, hasta)).fetchone()[0]
            serie_raw = {r[0]: r[1] for r in con.execute(
                f"""SELECT strftime('{fmt}', fecha) AS k, SUM(total) FROM ventas
                    WHERE anulada=0 AND fecha >= ? AND fecha < ? GROUP BY k""", (desde, hasta))}
            top = filas(con.execute(
                """SELECT i.nombre, SUM(i.cantidad) AS unidades, SUM(i.subtotal) AS total
                   FROM venta_items i JOIN ventas v ON v.id=i.venta_id
                   WHERE v.anulada=0 AND v.fecha >= ? AND v.fecha < ?
                   GROUP BY i.producto_id ORDER BY total DESC LIMIT 5""", (desde, hasta)))
            por_metodo = filas(con.execute(
                """SELECT COALESCE(NULLIF(metodo_pago,''),'Efectivo') AS metodo, COUNT(*) AS ventas, SUM(total) AS total
                   FROM ventas WHERE anulada=0 AND fecha >= ? AND fecha < ?
                   GROUP BY metodo ORDER BY total DESC""", (desde, hasta)))
        # serie completa (con ceros) para el gráfico
        if gran == "hora":
            claves = [f"{h:02d}" for h in range(24)]
            etiquetas = [f"{h}h" for h in range(24)]
        elif gran == "dia":
            d0 = dt.date.fromisoformat(desde)
            dias = [d0 + dt.timedelta(days=i) for i in range((dt.date.fromisoformat(hasta) - d0).days)]
            claves = [d.isoformat() for d in dias]
            etiquetas = ([f"{DIAS_SEMANA[d.weekday()][:3]} {d.day}" for d in dias] if periodo == "semana" else [str(d.day) for d in dias])
        else:
            m0 = int(desde[5:7])
            cant = 3 if periodo == "trimestre" else 12
            claves = [f"{m:02d}" for m in range(m0, m0 + cant)]
            etiquetas = [MESES[m - 1][:3] for m in range(m0, m0 + cant)]
        # + lo vendido en Rápido que aún no se pasa a Ventas (es plata que entró igual)
        rap = self._rapido_lineas(desde, hasta) if con_rapido else {"ventas": [], "costo": 0, "sin_costo": 0, "venta_sin_costo": 0}
        top_todo = {}
        with conectar() as con:
            for r in con.execute(
                    """SELECT i.nombre, SUM(i.cantidad) AS unidades, SUM(i.subtotal) AS total
                       FROM venta_items i JOIN ventas v ON v.id=i.venta_id
                       WHERE v.anulada=0 AND v.fecha >= ? AND v.fecha < ? GROUP BY i.producto_id""", (desde, hasta)):
                top_todo[normalizar(r["nombre"])] = {"nombre": r["nombre"], "unidades": r["unidades"], "total": r["total"]}
        metodos = {m["metodo"]: m for m in por_metodo}
        r_total = r_ventas = 0
        for v in rap["ventas"]:
            r_total += v["total"]; r_ventas += 1
            k = v["fecha"][11:13] if gran == "hora" else v["fecha"][:10] if gran == "dia" else v["fecha"][5:7]
            serie_raw[k] = (serie_raw.get(k) or 0) + v["total"]
            m = metodos.setdefault(v["metodo_pago"] or "Efectivo", {"metodo": v["metodo_pago"] or "Efectivo", "ventas": 0, "total": 0})
            m["ventas"] += 1; m["total"] += v["total"]
            for i in v["items"]:
                unidades += i["cantidad"]
                t = top_todo.setdefault(normalizar(i["nombre"]), {"nombre": i["nombre"], "unidades": 0, "total": 0})
                t["unidades"] += i["cantidad"]; t["total"] += i["subtotal"]
        if rap["ventas"]:
            top = sorted(top_todo.values(), key=lambda t: -t["total"])[:5]
            por_metodo = sorted(metodos.values(), key=lambda m: -m["total"])
        tot["ventas"] += r_ventas
        tot["total"] = round(tot["total"] + r_total, 2)
        tot["costo"] = round(tot["costo"] + rap["costo"], 2)
        tot["rapido"] = {"ventas": r_ventas, "total": round(r_total, 2), "sin_costo": rap["sin_costo"],
                         "venta_sin_costo": round(rap["venta_sin_costo"], 2)}
        serie = [{"k": e, "v": round(serie_raw.get(c, 0) or 0, 2)} for c, e in zip(claves, etiquetas)]
        franjas = por_franjas(self._ventas_todas(desde, hasta) if con_rapido else [])
        tot["unidades"] = unidades
        # la ganancia solo con lo que tiene precio proveedor (sin inventar el costo de lo rápido)
        tot["ganancia"] = round(tot["total"] - rap["venta_sin_costo"] - tot["costo"], 2)
        tot["ticket"] = round(tot["total"] / tot["ventas"], 2) if tot["ventas"] else 0
        return {"periodo": periodo, "etiqueta": etiqueta, "desde": desde, "hasta": hasta,
                "totales": tot, "serie": serie, "franjas": franjas, "top": top, "por_metodo": por_metodo}

    # ================================================================ MÉTRICAS, META Y SUGERENCIAS
    def _ventas_todas(self, desde, hasta):
        """Ventas del inventario + las de Rápido que aún no se pasan (también son plata que entró).
        Las de Rápido no tienen costo todavía: cuentan para la meta, no para el margen."""
        with conectar() as con:
            out = [{**r, "origen": "principal"} for r in filas(con.execute(
                "SELECT id, fecha, total, costo FROM ventas WHERE anulada = 0 AND fecha >= ? AND fecha < ?", (desde, hasta)))]
        costos = {v["id"]: v for v in self._rapido_lineas(desde, hasta)["ventas"]}
        with conectar_rapido() as rc:
            out += [{**r, "costo": costos.get(r["id"], {}).get("_costo"), "con_costo": costos.get(r["id"], {}).get("_con_costo", 0),
                     "origen": "rapido"} for r in filas(rc.execute(
                "SELECT id, fecha, total FROM ventas WHERE anulada = 0 AND principal_id IS NULL AND fecha >= ? AND fecha < ?",
                (desde, hasta)))]
        return out

    def dias_recientes(self, hasta: str | None = None, n: int = 14):
        """Lo vendido en cada uno de los últimos `n` días hasta `hasta` (para elegir el día en Reportes),
        y el último día que tuvo ventas (Reportes abre ahí si hoy todavía no se ha vendido nada)."""
        try:
            h = dt.date.fromisoformat(str(hasta)[:10]) if hasta else dt.date.today()
        except ValueError:
            h = dt.date.today()
        n = max(1, min(int(n or 14), 62))
        d0 = h - dt.timedelta(days=n - 1)
        por = {}
        for v in self._ventas_todas(d0.isoformat(), (h + dt.timedelta(days=1)).isoformat()):
            x = por.setdefault(v["fecha"][:10], [0.0, 0])
            x[0] += v["total"]; x[1] += 1
        dias = [{"fecha": (d0 + dt.timedelta(days=i)).isoformat(), "dia": DIAS_SEMANA[(d0 + dt.timedelta(days=i)).weekday()],
                 "total": round(por.get((d0 + dt.timedelta(days=i)).isoformat(), [0, 0])[0], 2),
                 "ventas": por.get((d0 + dt.timedelta(days=i)).isoformat(), [0, 0])[1]} for i in range(n)]
        ultimo = None
        with conectar() as con:
            r = con.execute("SELECT MAX(fecha) FROM ventas WHERE anulada = 0").fetchone()[0]
        with conectar_rapido() as rc:
            r2 = rc.execute("SELECT MAX(fecha) FROM ventas WHERE anulada = 0 AND principal_id IS NULL").fetchone()[0]
        ultimo = max([x for x in (r, r2) if x], default=None)
        return {"dias": dias, "ultimo": ultimo[:10] if ultimo else None}

    def _pesos_semana(self, hasta: dt.date):
        """Qué parte de las ventas cae en cada día de la semana (8 semanas antes de `hasta`).
        Con poca historia todos los días pesan igual."""
        desde = hasta - dt.timedelta(days=56)
        tot = [0.0] * 7
        dias_con = set()
        for v in self._ventas_todas(desde.isoformat(), hasta.isoformat()):
            d = dt.date.fromisoformat(v["fecha"][:10])
            tot[d.weekday()] += v["total"]
            dias_con.add(d)
        if len(dias_con) < 10 or not sum(tot):
            return [1 / 7] * 7, False
        # cada día de la semana aparece 8 veces en 56 días: el total ya es comparable
        suav = [t + sum(tot) * 0.02 for t in tot]   # que ningún día quede en cero por un día malo
        return [t / sum(suav) for t in suav], True

    def metricas(self, periodo: str = "mes", ref: str | None = None):
        """Cuándo se vende más en el periodo: por hora del día y por día de la semana, el pico y los tipos de producto."""
        desde, hasta, etiqueta, gran = rango_periodo(periodo, ref)
        ventas = self._ventas_todas(desde, hasta)
        horas = [{"h": h, "total": 0.0, "ventas": 0} for h in range(24)]
        semana = [{"dia": DIAS_SEMANA[i], "total": 0.0, "ventas": 0, "fechas": set()} for i in range(7)]
        por_fecha = {}
        for v in ventas:
            h = int(v["fecha"][11:13] or 0)
            horas[h]["total"] += v["total"]; horas[h]["ventas"] += 1
            d = dt.date.fromisoformat(v["fecha"][:10])
            semana[d.weekday()]["total"] += v["total"]; semana[d.weekday()]["ventas"] += 1
            por_fecha[d] = por_fecha.get(d, 0) + v["total"]
        # cuántas veces aparece cada día de la semana en el periodo (hasta hoy): para el promedio
        d0, d1 = dt.date.fromisoformat(desde), min(dt.date.fromisoformat(hasta), dt.date.today() + dt.timedelta(days=1))
        veces = [0] * 7
        for i in range(max((d1 - d0).days, 0)):
            veces[(d0 + dt.timedelta(days=i)).weekday()] += 1
        for i, s_ in enumerate(semana):
            s_.pop("fechas")
            s_["total"] = round(s_["total"], 2)
            s_["promedio"] = round(s_["total"] / veces[i], 2) if veces[i] else 0
        for h in horas:
            h["total"] = round(h["total"], 2)
        total = sum(v["total"] for v in ventas)
        con_ventas = [h for h in horas if h["total"] > 0]
        # franja de 2 horas seguidas con más ventas
        franja = max(range(23), key=lambda h: horas[h]["total"] + horas[h + 1]["total"]) if con_ventas else None
        mejor_dia = max(por_fecha.items(), key=lambda x: x[1]) if por_fecha else None
        return {
            "etiqueta": etiqueta, "desde": desde, "hasta": hasta, "total": round(total, 2), "ventas": len(ventas),
            "horas": horas, "semana": semana, "franjas": por_franjas(ventas),
            "franja": {"desde": franja, "hasta": franja + 2,
                       "total": round(horas[franja]["total"] + horas[franja + 1]["total"], 2)} if franja is not None else None,
            "mejor_dia": {"fecha": mejor_dia[0].isoformat(), "dia": DIAS_SEMANA[mejor_dia[0].weekday()],
                          "total": round(mejor_dia[1], 2)} if mejor_dia else None,
            **self._tipos_vendidos(desde, hasta),
        }

    def _tipos_vendidos(self, desde, hasta):
        """Qué tipos de producto se venden más y cuáles dejan más margen.
        Cuenta las ventas de Ventas y las de Vender (Rápido) que aún no se pasan:
        - lo que ya está en el inventario (o se vendió de él) va por su tipo, con su precio proveedor;
        - lo registrado solo en Vender (todavía sin stock) va aparte, en «sin_registrar», por producto:
          cuando se pasa al inventario empieza a contar en su tipo."""
        with conectar() as con:
            prods = {p["id"]: p for p in self._productos_con_refs(con, "1=1")}
            items = filas(con.execute(
                """SELECT i.producto_id, i.cantidad, i.subtotal, i.costo_unit, v.total AS v_total, v.descuento AS v_desc
                   FROM venta_items i JOIN ventas v ON v.id = i.venta_id
                   WHERE v.anulada = 0 AND v.fecha >= ? AND v.fecha < ?""", (desde, hasta)))
        tipo_de = lambda pid: (prods.get(pid) or {}).get("tipo") or "Sin tipo"
        tipos, sin_reg = {}, {}
        def sumar(tipo, cant, neto, costo, de_rapido):
            t = tipos.setdefault(tipo, {"unidades": 0, "total": 0.0, "costo": 0.0, "de_rapido": 0})
            t["unidades"] += cant; t["total"] += neto; t["costo"] += costo
            if de_rapido:
                t["de_rapido"] += cant
        for i in items:
            # el descuento de la venta se reparte entre sus productos
            bruto = i["v_total"] + (i["v_desc"] or 0)
            neto = i["subtotal"] * (i["v_total"] / bruto) if bruto else i["subtotal"]
            sumar(tipo_de(i["producto_id"]), i["cantidad"], neto, (i["costo_unit"] or 0) * i["cantidad"], False)
        with conectar_rapido() as rc:
            ventas = self._r_ventas(rc, "anulada = 0 AND principal_id IS NULL AND fecha >= ? AND fecha < ?", (desde, hasta), 100000)
            rprods = {r["id"]: r for r in filas(rc.execute("SELECT id, nombre, tipo, costo, principal_id FROM productos"))}
        for v in ventas:
            if v["metodo_pago"] == METODO_APARTADO:
                continue
            sub = sum(i["subtotal"] for i in v["items"]) or 1
            for i in v["items"]:
                neto = i["subtotal"] - (v["descuento"] or 0) * i["subtotal"] / sub
                rp = rprods.get(i["producto_id"]) if i["origen"] == "rapido" else None
                pid = i.get("descontado_id") or (i["producto_id"] if i["origen"] == "principal" else (rp or {}).get("principal_id"))
                if pid and pid in prods:   # ya está en el inventario: cuenta en su tipo, con su precio proveedor
                    sumar(tipo_de(pid), i["cantidad"], neto, (prods[pid]["costo"] or 0) * i["cantidad"], True)
                else:                      # registrado solo en Vender: aún sin stock ni costo confiable
                    k = normalizar(i["nombre"])
                    x = sin_reg.setdefault(k, {"nombre": i["nombre"], "tipo": (rp or {}).get("tipo") or "", "unidades": 0, "total": 0.0})
                    x["unidades"] += i["cantidad"]; x["total"] += neto
        total = sum(t["total"] for t in tipos.values()) or 1
        out = []
        for nombre, t in tipos.items():
            g = t["total"] - t["costo"]
            out.append({"tipo": nombre, "unidades": t["unidades"], "total": round(t["total"], 2), "ganancia": round(g, 2),
                        "margen": round(g / t["total"] * 100, 1) if t["total"] else 0, "participacion": round(t["total"] / total * 100, 1)})
        out.sort(key=lambda t: t["ganancia"], reverse=True)
        if out:   # «estrella»: de los que más ganancia dejan y con margen igual o mayor al promedio
            margen_prom = sum(t["ganancia"] for t in out) / total * 100
            for k, t in enumerate(out):
                t["estrella"] = k < max(1, len(out) // 2) and t["margen"] >= margen_prom
        for t in out:
            t["de_rapido"] = tipos[t["tipo"]]["de_rapido"]
        sin = sorted(({**x, "total": round(x["total"], 2)} for x in sin_reg.values()), key=lambda x: (-x["unidades"], -x["total"]))
        return {"tipos": out, "sin_registrar": sin}

    def guardar_meta(self, mes: str, monto):
        try:
            dt.date.fromisoformat(f"{mes}-01")
            monto = round(float(monto), 2)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Revisa el mes y el monto de la meta"}
        if monto <= 0:
            return {"ok": False, "error": "La meta debe ser mayor que 0"}
        with conectar() as con:
            con.execute("INSERT INTO metas (mes, monto) VALUES (?, ?) ON CONFLICT(mes) DO UPDATE SET monto = excluded.monto", (mes, monto))
        return {"ok": True}

    def _meta_de(self, mes):
        """La meta del mes; si no se puso, la del último mes que tenga (o la inicial)."""
        with conectar() as con:
            r = con.execute("SELECT monto, mes FROM metas WHERE mes <= ? ORDER BY mes DESC LIMIT 1", (mes,)).fetchone()
        return (r["monto"], r["mes"] == mes) if r else (META_INICIAL, False)

    def meta_mes(self, ref: str | None = None):
        """Seguimiento de la meta del mes: cuánto va, cuánto falta, el plan por semana y por día, y consejos."""
        d = dt.date.fromisoformat(ref) if ref else dt.date.today()
        ini = d.replace(day=1)
        fin = (ini + dt.timedelta(days=32)).replace(day=1)
        mes = ini.strftime("%Y-%m")
        meta, propia = self._meta_de(mes)
        hoy = dt.date.today()
        ventas = self._ventas_todas(ini.isoformat(), fin.isoformat())
        dias_mes = (fin - ini).days
        dias = [ini + dt.timedelta(days=i) for i in range(dias_mes)]
        pesos, con_historia = self._pesos_semana(min(hoy, fin))
        plan = {x: meta * pesos[x.weekday()] / sum(pesos[y.weekday()] for y in dias) for x in dias}
        por_dia = {x: {"total": 0.0, "principal": 0.0, "costo": 0.0, "ventas": 0} for x in dias}
        for v in ventas:
            x = por_dia[dt.date.fromisoformat(v["fecha"][:10])]
            x["total"] += v["total"]; x["ventas"] += 1
            if v["origen"] == "principal":
                x["principal"] += v["total"]; x["costo"] += v["costo"] or 0
            elif v.get("con_costo"):   # lo de Rápido con precio proveedor también deja ganancia conocida
                x["con_costo"] = x.get("con_costo", 0) + v["con_costo"]; x["costo"] += v["costo"] or 0
        vendido = sum(x["total"] for x in por_dia.values())
        rapido = vendido - sum(x["principal"] for x in por_dia.values())
        principal = vendido - rapido + sum(x.get("con_costo", 0) for x in por_dia.values())   # lo que tiene costo conocido
        ganancia = principal - sum(x["costo"] for x in por_dia.values())
        n_ventas = sum(x["ventas"] for x in por_dia.values())
        estado = "pasado" if fin <= hoy else "futuro" if ini > hoy else "actual"
        transcurridos = [x for x in dias if x <= hoy]
        restantes = [x for x in dias if x >= hoy] if estado == "actual" else (dias if estado == "futuro" else [])
        esperado = sum(plan[x] for x in transcurridos)   # donde deberías ir hoy según el plan
        frac = esperado / meta if meta else 0
        proyeccion = vendido / frac if frac > 0 else 0
        falta = max(meta - vendido, 0)
        peso_rest = sum(pesos[x.weekday()] for x in restantes)
        ajustado = {x: falta * pesos[x.weekday()] / peso_rest for x in restantes} if peso_rest else {}
        ticket = vendido / n_ventas if n_ventas else 0
        # semanas del mes (lunes a domingo, cortadas al mes)
        semanas, actual = [], []
        for x in dias:
            actual.append(x)
            if x.weekday() == 6 or x == dias[-1]:
                tot = sum(por_dia[y]["total"] for y in actual)
                pri = sum(por_dia[y]["principal"] + por_dia[y].get("con_costo", 0) for y in actual)
                cos = sum(por_dia[y]["costo"] for y in actual)
                semanas.append({
                    "n": len(semanas) + 1, "desde": actual[0].isoformat(), "hasta": actual[-1].isoformat(),
                    "meta": round(sum(plan[y] for y in actual), 2), "vendido": round(tot, 2),
                    "ganancia": round(pri - cos, 2), "margen": round((pri - cos) / pri * 100, 1) if pri else None,
                    "ventas": sum(por_dia[y]["ventas"] for y in actual),
                    "estado": "pasada" if actual[-1] < hoy else "futura" if actual[0] > hoy else "actual",
                    "falta_ajustada": round(sum(ajustado.get(y, 0) for y in actual), 2),
                })
                actual = []
        res = {
            "mes": mes, "etiqueta": f"{MESES[ini.month - 1]} {ini.year}", "meta": meta, "meta_propia": propia,
            "estado": estado, "vendido": round(vendido, 2), "rapido": round(rapido, 2), "ganancia": round(ganancia, 2),
            "margen": round(ganancia / principal * 100, 1) if principal else None, "ventas": n_ventas, "ticket": round(ticket, 2),
            "avance": round(vendido / meta * 100, 1) if meta else 0, "esperado": round(esperado, 2),
            "proyeccion": round(proyeccion, 2), "falta": round(falta, 2),
            "dias_mes": dias_mes, "dias_restantes": len(restantes),
            "por_dia_necesario": round(falta / len(restantes), 2) if restantes else 0,
            "promedio_dia": round(vendido / len(transcurridos), 2) if transcurridos and estado != "futuro" else 0,
            "meta_hoy": round(ajustado.get(hoy, 0), 2),
            "con_historia": con_historia, "pesos": [round(w * 100, 1) for w in pesos],
            "dias": [{"fecha": x.isoformat(), "plan": round(plan[x], 2), "vendido": round(por_dia[x]["total"], 2),
                      "ajustado": round(ajustado.get(x, 0), 2)} for x in dias],
            "semanas": semanas,
        }
        res["consejos"] = self._consejos(res, pesos)
        return res

    def _consejos(self, m, pesos):
        """Ideas concretas para llegar a la meta, en palabras simples."""
        out = []
        dinero = lambda n: "$" + f"{n:,.0f}".replace(",", ".")
        if m["estado"] == "pasado":
            out.append({"t": "Resultado", "d": (f"Se cumplió la meta: {dinero(m['vendido'])} de {dinero(m['meta'])}." if m["vendido"] >= m["meta"]
                        else f"Faltaron {dinero(m['falta'])} para la meta ({m['avance']}%).")})
        elif m["falta"] <= 0:
            out.append({"t": "Meta cumplida", "d": f"Ya vendiste {dinero(m['vendido'])}. Todo lo que venga es extra."})
        else:
            if m["estado"] == "actual" and m["esperado"] > 0:
                dif = m["vendido"] - m["esperado"]
                out.append({"t": "Vas adelantado" if dif >= 0 else "Vas atrasado",
                            "d": (f"Según el plan deberías llevar {dinero(m['esperado'])} y llevas {dinero(m['vendido'])} "
                                  f"({'+' if dif >= 0 else '−'}{dinero(abs(dif))}). Al ritmo de hoy cerrarías el mes en {dinero(m['proyeccion'])}.")})
            out.append({"t": "Cuánto vender", "d": f"Faltan {dinero(m['falta'])} en {m['dias_restantes']} días: unos {dinero(m['por_dia_necesario'])} por día"
                        + (f" (hoy vendes en promedio {dinero(m['promedio_dia'])})." if m["promedio_dia"] else ".")})
            if m["ticket"] > 0 and m["dias_restantes"]:
                n = m["falta"] / m["ticket"]
                out.append({"t": "En ventas", "d": f"Con tu venta promedio de {dinero(m['ticket'])} son unas {round(n)} ventas más "
                            f"(≈ {max(1, round(n / m['dias_restantes']))} por día). Ofrecer un vidrio o un estuche con cada venta sube ese promedio."})
        if m["con_historia"]:
            orden = sorted(range(7), key=lambda i: pesos[i], reverse=True)
            pl_ = lambda i: DIAS_SEMANA[i].lower() + ("" if DIAS_SEMANA[i].endswith("s") else "s")   # sábados, lunes
            fuertes = [pl_(i) for i in orden[:2]]
            out.append({"t": "Días fuertes", "d": f"Los {fuertes[0]} y {fuertes[1]} se vende más ({round((pesos[orden[0]] + pesos[orden[1]]) * 100)}% de la semana): "
                        f"ten todo el stock y el personal listos esos días. Los {pl_(orden[-1])} se vende menos: buen día para promociones."})
        if m["margen"] is not None and m["margen"] < 45:
            out.append({"t": "Margen", "d": f"El margen del mes va en {m['margen']}%: revisa los descuentos y empuja los tipos con mejor margen (tabla de abajo)."})
        if m["rapido"] > 0:
            out.append({"t": "Rápido", "d": f"{dinero(m['rapido'])} vendidos en Rápido cuentan para la meta, pero no para el margen hasta pasarlos al inventario."})
        return out

    def sugerencias_stock(self, ref: str | None = None, dias: int = 30):
        """Qué reponer para no quedarse sin lo que más se vende (según los últimos `dias`) y alcanzar la meta."""
        d = dt.date.fromisoformat(ref) if ref else dt.date.today()
        hasta = d + dt.timedelta(days=1)
        desde = hasta - dt.timedelta(days=dias)
        with conectar() as con:
            prods = {p["id"]: p for p in self._productos_con_refs(con, "p.activo = 1")}
            vend = {r[0]: r[1] for r in con.execute(
                """SELECT i.producto_id, SUM(i.cantidad) FROM venta_items i JOIN ventas v ON v.id = i.venta_id
                   WHERE v.anulada = 0 AND v.fecha >= ? AND v.fecha < ? GROUP BY i.producto_id""", (desde.isoformat(), hasta.isoformat()))}
        with conectar_rapido() as rc:   # lo que se vende en Rápido sin estar en el inventario
            enlazados = {r[0]: r[1] for r in rc.execute("SELECT id, principal_id FROM productos WHERE principal_id IS NOT NULL")}
            rap = filas(rc.execute(
                """SELECT i.origen, i.producto_id, i.nombre, SUM(i.cantidad) AS u, SUM(i.subtotal) AS total
                   FROM venta_items i JOIN ventas v ON v.id = i.venta_id
                   WHERE v.anulada = 0 AND v.principal_id IS NULL AND v.fecha >= ? AND v.fecha < ?
                   GROUP BY i.origen, i.producto_id""", (desde.isoformat(), hasta.isoformat())))
        sin_inventario = []
        for r in rap:
            pid = r["producto_id"] if r["origen"] == "principal" else enlazados.get(r["producto_id"])
            if pid:
                vend[pid] = vend.get(pid, 0) + r["u"]
            else:
                sin_inventario.append({"nombre": r["nombre"], "unidades": r["u"], "total": round(r["total"], 2)})
        sin_inventario.sort(key=lambda x: x["unidades"], reverse=True)
        meta = self.meta_mes(d.isoformat())
        # si al ritmo actual no se llega a la meta, hay que tener más mercancía en la misma proporción
        factor = 1.0
        if meta["estado"] == "actual" and meta["proyeccion"] > 0 and meta["proyeccion"] < meta["meta"]:
            factor = min(meta["meta"] / meta["proyeccion"], 2.0)
        out = []
        for pid, u in vend.items():
            p = prods.get(pid)
            if not p or u <= 0:
                continue
            dias_vida = max(7, min(dias, (d - dt.date.fromisoformat(p["creado"][:10])).days + 1))
            por_dia = u / dias_vida
            cubre = p["stock"] / por_dia if por_dia else None
            objetivo = math.ceil(por_dia * 30 * factor)   # stock para un mes
            margen = (p["precio"] - p["costo"]) / p["precio"] * 100 if p["precio"] else 0
            out.append({"id": pid, "nombre": p["nombre_completo"], "tipo": p["tipo"], "vendidas": u,
                        "por_semana": round(por_dia * 7, 1), "stock": p["stock"],
                        "dias_cubre": round(cubre, 1) if cubre is not None else None, "objetivo": objetivo,
                        "pedir": max(0, objetivo - p["stock"]), "costo": p["costo"], "margen": round(margen, 1),
                        "inversion": round(max(0, objetivo - p["stock"]) * p["costo"], 2),
                        "urgente": cubre is not None and cubre < 7})
        out.sort(key=lambda x: (not x["urgente"], -x["pedir"] * x["margen"]))
        return {"dias": dias, "factor": round(factor, 2), "productos": out, "sin_inventario": sin_inventario[:10],
                "inversion": round(sum(x["inversion"] for x in out), 2)}

    # ---------- historial de registros (productos nuevos, reposiciones y ajustes de stock)
    def historial_registros(self, periodo: str = "mes", ref: str | None = None, q: str = ""):
        """Registros de mercancía agrupados por día, con inversión y márgenes.
        Cada fila es un movimiento: «nuevo» (producto creado), «reposicion» (+stock) o «ajuste» (−stock)."""
        desde, hasta, etiqueta, _ = rango_periodo(periodo, ref)
        with conectar() as con:
            prods = {p["id"]: p for p in self._productos_con_refs(con, "1=1")}
            movs = filas(con.execute(
                """SELECT id, producto_id, cantidad, costo_unit, precio_unit, nota, fecha FROM entradas
                   WHERE fecha >= ? AND fecha < ? ORDER BY fecha DESC, id DESC""", (desde, hasta)))
            con_entrada = {r[0] for r in con.execute("SELECT DISTINCT producto_id FROM entradas")}
            primera = {r[0]: r[1] for r in con.execute("SELECT producto_id, MIN(id) FROM entradas GROUP BY producto_id")}
        filas_ = []
        for m in movs:
            p = prods.get(m["producto_id"])
            if not p:
                continue
            tipo = "ajuste" if m["cantidad"] < 0 else ("nuevo" if primera.get(p["id"]) == m["id"] else "reposicion")
            filas_.append(self._fila_registro(p, m["fecha"], tipo, m["cantidad"], m["costo_unit"],
                                              m["precio_unit"] if m["precio_unit"] is not None else p["precio"], m["nota"]))
        # productos creados sin stock (p. ej. desde el celular): también son registros del día
        for p in prods.values():
            if p["id"] not in con_entrada and desde <= p["creado"] < hasta:
                filas_.append(self._fila_registro(p, p["creado"], "nuevo", 0, p["costo"], p["precio"], "Sin stock inicial"))
        tokens = normalizar(q).split()
        if tokens:
            def ok_(f):
                tipo, refs = partes_nombre(f["producto"])
                return coincidencia(tokens, f"{tipo} {f['codigo']} {f['nota']}", refs)
            filas_ = [f for f in filas_ if ok_(f)]
        filas_.sort(key=lambda f: (f["fecha"], f["id_mov"]), reverse=True)
        dias = {}
        for f in filas_:
            dias.setdefault(f["fecha"][:10], []).append(f)
        resumen_dias = [{"fecha": d, **self._totales_registro(fs), "registros": fs} for d, fs in dias.items()]
        return {"periodo": periodo, "etiqueta": etiqueta, "desde": desde, "hasta": hasta,
                "totales": self._totales_registro(filas_), "dias": resumen_dias}

    def bitacora(self, periodo: str = "mes", ref: str | None = None, q: str = ""):
        """Registros completos por día: ventas (de Vender/Rápido y de Ventas), mercancía que entró,
        productos registrados en Rápido, comprobantes (con la hora en que se subieron), gastos,
        abonos de apartados y cambios (ediciones, anulaciones, borrados)."""
        reg = self.historial_registros(periodo, ref, q)
        rap = self.rapido_registro(periodo, ref)
        desde, hasta = reg["desde"], reg["hasta"]
        with conectar() as con:
            cambios = filas(con.execute("SELECT * FROM actividad WHERE fecha >= ? AND fecha < ? AND tipo != 'comprobante' ORDER BY fecha DESC, id DESC",
                                        (desde, hasta)))
        tokens = normalizar(q).split()
        celus = self._nombres_celulares()
        def coincide(*textos):
            t = normalizar(" ".join(str(x or "") for x in textos))
            return all(k in t for k in tokens)
        def hora_foto(nombre):
            try:
                return dt.datetime.fromtimestamp((FOTOS_DIR / nombre).stat().st_mtime).isoformat(timespec="seconds")
            except (OSError, TypeError, ValueError):
                return None
        dias = {}
        def dia(f):
            return dias.setdefault(f[:10], {"fecha": f[:10], "ventas": [], "ingresos": [], "registrados": [], "comprobantes": [],
                                            "gastos": [], "abonos": [], "cambios": [], "n_ventas": 0, "total": 0.0, "efectivo": 0.0,
                                            "transferencias": 0.0, "gastado": 0.0, "queda": 0.0, "invertido": 0.0})
        for d in rap["dias"]:
            for v, origen in [(v, "rapido") for v in d["ventas"]] + [(v, "ventas") for v in d["principales"]]:
                items = v.get("items") or []
                if tokens and not coincide(v.get("nota"), v.get("metodo_pago"), *[i["nombre"] for i in items]):
                    continue
                fila = {"origen": origen, "id": v["id"], "fecha": v["fecha"], "total": v["total"], "metodo_pago": v.get("metodo_pago") or "Efectivo",
                        "anulada": bool(v["anulada"]), "nota": v.get("nota") or "", "descuento": v.get("descuento") or 0,
                        "pasada": v.get("principal_id") if origen == "rapido" else None,
                        "items": [{"nombre": i["nombre"], "cantidad": i["cantidad"], "subtotal": i["subtotal"],
                                   "descontado": bool(i.get("descontado_id")) or i.get("origen") == "principal"} for i in items],
                        "comprobante": v.get("comprobante"), "comprobante_hora": hora_foto(v["comprobante"]) if v.get("comprobante") else None,
                        "quien": f"{celus.get(v['dispositivo_id'], 'Celular')} (celular)" if v.get("dispositivo_id") else ""}
                x = dia(v["fecha"]); x["ventas"].append(fila)
                if fila["comprobante"]:
                    x["comprobantes"].append({"origen": origen, "venta": v["id"], "total": v["total"], "metodo_pago": fila["metodo_pago"],
                                              "hora": fila["comprobante_hora"], "comprobante": fila["comprobante"]})
            for pr in d["productos"]:
                if tokens and not coincide(pr["nombre"]):
                    continue
                dia(pr["creado"])["registrados"].append({"id": pr["id"], "nombre": pr["nombre"], "precio": pr["precio"], "costo": pr.get("costo"),
                                                          "fecha": pr["creado"], "pasado": bool(pr.get("principal_id") or pr.get("extraido"))})
            if not tokens:
                x = dia(d["fecha"])
                x["gastos"] = d["gastos"]; x["abonos"] = d["abonos"]
                x.update(n_ventas=d["n_ventas"], total=d["total"], efectivo=d["efectivo"], transferencias=d["transferencias"],
                         gastado=d["gastado"], queda=d["queda"])
        for d in reg["dias"]:
            x = dia(d["fecha"]); x["ingresos"] = d["registros"]; x["invertido"] = d["inversion"]
            x["resumen_ingresos"] = {k: d[k] for k in ("nuevos", "reposiciones", "ajustes", "unidades", "inversion", "ganancia_esperada", "margen_pct")}
        for c in cambios:
            if tokens and not coincide(c["texto"]):
                continue
            dia(c["fecha"])["cambios"].append(c)
        out = sorted(dias.values(), key=lambda d: d["fecha"], reverse=True)
        for d in out:
            d["ventas"].sort(key=lambda v: v["fecha"], reverse=True)
            if tokens:   # con búsqueda, los totales son de lo que coincide
                vs = [v for v in d["ventas"] if not v["anulada"]]
                d["n_ventas"], d["total"] = len(vs), round(sum(v["total"] for v in vs), 2)
        vivas = lambda d: [v for v in d["ventas"] if not v["anulada"]]
        tot = {"total": round(sum(d["total"] for d in out), 2), "gastado": round(sum(d["gastado"] for d in out), 2),
               "invertido": round(sum(d["invertido"] for d in out), 2), "n_ventas": sum(d["n_ventas"] for d in out),
               "de_rapido": sum(1 for d in out for v in vivas(d) if v["origen"] == "rapido"),
               "de_ventas": sum(1 for d in out for v in vivas(d) if v["origen"] == "ventas"),
               "registrados": sum(len(d["registrados"]) for d in out), "comprobantes": sum(len(d["comprobantes"]) for d in out),
               "cambios": sum(len(d["cambios"]) for d in out), "nuevos": reg["totales"]["nuevos"],
               "reposiciones": reg["totales"]["reposiciones"], "unidades": reg["totales"]["unidades"]}
        tot["queda"] = round(tot["total"] - tot["gastado"], 2)
        return {"periodo": periodo, "etiqueta": reg["etiqueta"], "desde": desde, "hasta": hasta, "totales": tot, "dias": out}

    _seq_registro = 0

    def _fila_registro(self, p, fecha, tipo, cantidad, costo, precio, nota):
        Api._seq_registro += 1
        costo, precio = float(costo or 0), float(precio or 0)
        margen = precio - costo
        return {"id_mov": Api._seq_registro, "producto_id": p["id"], "producto": p["nombre_completo"], "tipo_producto": p["tipo"],
                "icono": p["icono"], "codigo": p["codigo"] or "", "activo": bool(p["activo"]), "fecha": fecha, "movimiento": tipo,
                "cantidad": cantidad, "costo_unit": costo, "precio_unit": precio, "nota": nota or "",
                "inversion": round(costo * max(cantidad, 0), 2), "valor_venta": round(precio * max(cantidad, 0), 2),
                "ganancia_unit": round(margen, 2), "margen_pct": round(margen / precio * 100, 1) if precio else 0.0}

    @staticmethod
    def _totales_registro(fs):
        entran = [f for f in fs if f["cantidad"] > 0]
        inversion = sum(f["inversion"] for f in entran)
        valor = sum(f["valor_venta"] for f in entran)
        return {"nuevos": sum(1 for f in fs if f["movimiento"] == "nuevo"),
                "reposiciones": sum(1 for f in fs if f["movimiento"] == "reposicion"),
                "ajustes": sum(1 for f in fs if f["movimiento"] == "ajuste"),
                "unidades": sum(f["cantidad"] for f in entran),
                "inversion": round(inversion, 2), "valor_venta": round(valor, 2),
                "ganancia_esperada": round(valor - inversion, 2),
                "margen_pct": round((valor - inversion) / valor * 100, 1) if valor else 0.0}

    # ================================================================ modo RÁPIDO
    # Base aparte (rapido.db): se registran productos solo con nombre y precio, y se vende sin
    # cantidades ni ubicación. Puede vender productos del inventario principal (solo los lee).
    # Luego, desde Inventario/Ventas, se «extrae» lo rápido al inventario principal.

    @staticmethod
    def _r_vendidos(rc):
        """Por producto rápido: unidades vendidas (todas) y las que aún no se han pasado al principal."""
        return {r["producto_id"]: dict(r) for r in rc.execute(
            """SELECT i.producto_id, SUM(i.cantidad) AS unidades, SUM(i.subtotal) AS ingresos,
                      SUM(CASE WHEN v.principal_id IS NULL THEN i.cantidad ELSE 0 END) AS pendientes,
                      COUNT(DISTINCT CASE WHEN v.principal_id IS NULL THEN v.id END) AS ventas_pendientes,
                      MAX(v.fecha) AS ultima
               FROM venta_items i JOIN ventas v ON v.id = i.venta_id
               WHERE i.origen = 'rapido' AND v.anulada = 0 GROUP BY i.producto_id""")}

    def _r_productos(self, rc, con, where="activo = 1", args=()):
        vend = self._r_vendidos(rc)
        principal = {p["id"]: p for p in self._productos_con_refs(con, "1=1")}
        out = []
        for r in filas(rc.execute(f"SELECT * FROM productos WHERE {where} ORDER BY nombre COLLATE NOCASE", args)):
            v = vend.get(r["id"], {})
            if r.get("tipo") is None:          # registrados antes del corrector
                it = self._interpretar(r["nombre"], con)
                r["tipo"], r["refs"] = it["tipo"] or r["nombre"], it["refs"]
            else:
                r["refs"] = json.loads(r["refs"] or "[]")
            pp = principal.get(r["principal_id"]) if r["principal_id"] else None
            # las referencias a las que sirve: las suyas y, si ya pasó al inventario, también las que tenga allá
            todas, vistas = [], set()
            for x in list(r["refs"]) + (list(pp["refs"]) if pp else []):
                x = " ".join(str(x or "").split())
                if x and normalizar(x) not in vistas:
                    vistas.add(normalizar(x)); todas.append(x)
            out.append({**r, "refs_todas": todas, "origen": "rapido", "vendidos": v.get("unidades") or 0, "ingresos": round(v.get("ingresos") or 0, 2),
                        "pendientes": v.get("pendientes") or 0, "ventas_pendientes": v.get("ventas_pendientes") or 0,
                        "ultima_venta": v.get("ultima"), "extraido": bool(r["principal_id"]),
                        "principal": pp["nombre_completo"] if pp else None, "principal_codigo": pp["codigo"] if pp else None,
                        "principal_stock": pp["stock"] if pp else None})
        return out

    def _interpretar(self, texto, con=None):
        """Corrector con lo que ya existe en el inventario (tipos y referencias tal como están escritos)."""
        def con_datos(c):
            tipos = [r[0] for r in c.execute("SELECT nombre FROM tipos")]
            refs = [r[0] for r in c.execute("SELECT nombre FROM referencias")]
            return corrector.interpretar(texto, tipos, refs)
        if con is not None:
            return con_datos(con)
        with conectar() as c:
            return con_datos(c)

    def rapido_interpretar(self, texto: str):
        """Vista previa del corrector mientras se escribe."""
        return self._interpretar(texto)

    def rapido_productos(self, q: str = "", incluir_principal: bool = True):
        """Productos rápidos y, para vender, los del inventario principal (que no estén ya enlazados).
        La búsqueda también entiende errores: «samsum» encuentra «Samsung»."""
        tokens = normalizar(q).split()
        corregido = normalizar(self._interpretar(q)["nombre"]).replace("/", " ").split() if tokens else []
        def ok(r):
            if not tokens:
                return True
            refs = r.get("refs_todas") or r.get("refs") or []
            general = r["tipo"] if refs else r["nombre"]
            # también por el nombre completo, por si el tipo detectado no incluye alguna palabra que se escribió
            return any(coincidencia(t, g, refs) for t in (tokens, corregido) if t for g in (general, r["nombre"]))
        with conectar_rapido() as rc, conectar() as con:
            rapidos = [r for r in self._r_productos(rc, con) if ok(r)]
            principal = []
            if incluir_principal:
                enlazados = {r[0] for r in rc.execute("SELECT principal_id FROM productos WHERE principal_id IS NOT NULL")}
                vistos = {}
                for consulta in [q] + ([" ".join(corregido)] if corregido else []):
                    for p in self.listar_productos(consulta):
                        vistos.setdefault(p["id"], p)
                principal = [{"origen": "principal", "id": p["id"], "nombre": p["nombre_completo"], "precio": p["precio"],
                              "stock": p["stock"], "icono": p["icono"], "codigo": p["codigo"] or "",
                              "tipo": p["tipo"], "refs_todas": list(p["refs"])}
                             for p in vistos.values() if p["id"] not in enlazados]
        return {"rapidos": rapidos, "principal": principal}

    def rapido_guardar_producto(self, p: dict):
        """Guarda con el nombre corregido («estuche silicon a15» → «Estuche Silicon A15») y el tipo y las
        referencias que detecta el corrector. Con literal=True se guarda tal cual se escribió."""
        nombre = " ".join(str(p.get("nombre") or "").split())
        if not nombre:
            return {"ok": False, "error": "Escribe el nombre del producto"}
        if p.get("literal"):
            tipo, refs, correcciones = nombre, [], []
        else:
            it = self._interpretar(nombre)
            nombre, tipo, refs, correcciones = it["nombre"] or nombre, it["tipo"] or it["nombre"] or nombre, it["refs"], it["correcciones"]
        try:
            precio = round(float(p.get("precio") or 0), 2)
        except (TypeError, ValueError):
            precio = 0
        if precio <= 0:
            return {"ok": False, "error": "Escribe el precio de venta"}
        costo = None   # precio del proveedor: opcional
        if str(p.get("costo") if p.get("costo") is not None else "").strip():
            try:
                costo = round(float(str(p["costo"]).replace(",", ".")), 2)
            except ValueError:
                return {"ok": False, "error": "El precio del proveedor no es un número válido"}
            if costo <= 0:
                return {"ok": False, "error": "El precio del proveedor debe ser mayor que 0"}
            if costo > precio and not p.get("costo_mayor"):
                return {"ok": False, "error": "El precio del proveedor es mayor que el de venta: revísalo"}
        refs = self._sumar_refs(refs, p.get("refs_extra"))
        rid = int(p.get("id") or 0)
        try:
            creado = fecha_registro(p.get("fecha"))   # registrado el día que se vendió (si fue otro día)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        with conectar_rapido() as rc:
            for r in rc.execute("SELECT id, nombre FROM productos WHERE activo = 1 AND id != ?", (rid,)):
                if normalizar(r["nombre"]) == normalizar(nombre):
                    return {"ok": False, "error": f"Ya está registrado «{r['nombre']}»"}
            refs_json = json.dumps(refs, ensure_ascii=False)
            if rid:
                a = rc.execute("SELECT nombre, precio, costo FROM productos WHERE id=?", (rid,)).fetchone()
                rc.execute("UPDATE productos SET nombre=?, precio=?, tipo=?, refs=?, actualizado=? WHERE id=?",
                           (nombre, precio, tipo, refs_json, ahora(), rid))
                if a:
                    cambios = []
                    if a["nombre"] != nombre:
                        cambios.append(f"nombre «{a['nombre']}» → «{nombre}»")
                    if round(a["precio"] or 0) != round(precio or 0):
                        cambios.append(f"precio {dinero_txt(a['precio'])} → {dinero_txt(precio)}")
                    if "costo" in p and round(a["costo"] or 0) != round(costo or 0):
                        cambios.append(f"precio proveedor {dinero_txt(a['costo'])} → {dinero_txt(costo)}")
                    if cambios:
                        self._log("cambio", f"{nombre} (Rápido): " + "; ".join(cambios), "rapido")
                if "costo" in p:
                    rc.execute("UPDATE productos SET costo=? WHERE id=?", (costo, rid))
            else:
                rid = rc.execute("INSERT INTO productos (nombre, precio, tipo, refs, costo, creado, actualizado) VALUES (?,?,?,?,?,?,?)",
                                 (nombre, precio, tipo, refs_json, costo, creado, ahora())).lastrowid
        return {"ok": True, "id": rid, "nombre": nombre, "tipo": tipo, "refs": refs, "costo": costo, "correcciones": correcciones}

    def _sumar_refs(self, refs, extra):
        """Otras referencias a las que también sirve (opcional, se escriben aparte del nombre)."""
        out = list(refs)
        for x in extra or []:
            x = " ".join(str(x or "").split())
            if not x:
                continue
            with conectar() as con:
                conocidas = [r[0] for r in con.execute("SELECT nombre FROM referencias")]
            r = corrector.formatear_ref(x, conocidas)   # «y9 prime» → «Y9 Prime»
            if normalizar(r) not in {normalizar(y) for y in out}:
                out.append(r)
        return out

    def rapido_referencia(self, texto: str):
        """Cómo queda escrita una referencia que se añade a mano."""
        texto = " ".join(str(texto or "").split())
        return {"refs": self._sumar_refs([], [texto]) if texto else []}

    def rapido_eliminar_producto(self, rid: int):
        with conectar_rapido() as rc:
            n = rc.execute("""SELECT COUNT(DISTINCT v.id) FROM ventas v JOIN venta_items i ON i.venta_id = v.id
                              WHERE i.origen = 'rapido' AND i.producto_id = ? AND v.anulada = 0 AND v.principal_id IS NULL""",
                           (int(rid),)).fetchone()[0]
            apart = rc.execute("""SELECT COUNT(DISTINCT a.id) FROM apartados a JOIN apartado_items i ON i.apartado_id = a.id
                                  WHERE a.estado = 'pendiente' AND i.origen = 'rapido' AND i.producto_id = ?""", (int(rid),)).fetchone()[0]
            if apart:
                return {"ok": False, "error": "Tiene un apartado pendiente: entrégalo o cancélalo primero"}
            if n:
                return {"ok": False, "error": f"Tiene {n} venta{'s' if n != 1 else ''} sin pasar al inventario: pásalo primero "
                                             "(Inventario → Pasar productos nuevos) o anula esas ventas"}
            rc.execute("UPDATE productos SET activo=0, actualizado=? WHERE id=?", (ahora(), int(rid)))
        return {"ok": True}

    @una_escritura_a_la_vez
    def rapido_registrar_venta(self, items: list, metodo: str = "", descuento: float = 0, nota: str = "", fecha: str = "",
                               franja: str = ""):
        """Venta rápida: cada línea trae {origen, id, precio, cantidad=1}. El precio se puede cambiar.
        Con `fecha` («2026-12-22») queda en ese día: para ventas que no se alcanzaron a registrar.
        Con `franja` («15-18») queda en ese lapso del día: para lo que se anota tarde."""
        try:
            cuando = fecha_con_franja(fecha, franja)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        if not items:
            return {"ok": False, "error": "Agrega al menos un producto"}
        metodo = " ".join(str(metodo or "").split())
        if not metodo:
            return {"ok": False, "error": "Elige el método de pago"}
        lineas, subtotal, necesita = [], 0.0, {}
        with conectar_rapido() as rc, conectar() as con:
            for it in items:
                origen = "principal" if it.get("origen") == "principal" else "rapido"
                if origen == "rapido":
                    prod = rc.execute("SELECT id, nombre, precio, principal_id FROM productos WHERE id=? AND activo=1", (int(it["id"]),)).fetchone()
                    nombre = prod["nombre"] if prod else ""
                    inv = prod["principal_id"] if prod else None     # ya unido a un producto del inventario
                else:
                    prods = self._productos_con_refs(con, "p.id = ? AND p.activo = 1", (int(it["id"]),))
                    prod = prods[0] if prods else None
                    nombre = prod["nombre_completo"] if prod else ""
                    inv = prod["id"] if prod else None
                if not prod:
                    return {"ok": False, "error": "Hay un producto que ya no existe en la venta"}
                try:
                    precio = round(float(it.get("precio", prod["precio"])), 2)
                    cant = int(it.get("cantidad") or 1)
                except (TypeError, ValueError):
                    return {"ok": False, "error": f"Precio inválido en «{nombre}»"}
                if precio <= 0 or cant <= 0:
                    return {"ok": False, "error": f"Revisa el precio de «{nombre}»"}
                if inv:   # del inventario principal: tiene que haber stock (se descuenta ya)
                    st = con.execute("SELECT stock, activo FROM productos WHERE id=?", (inv,)).fetchone()
                    necesita[inv] = necesita.get(inv, 0) + cant
                    if not st or not st["activo"]:
                        inv = None   # el del inventario se borró: queda como rápido
                    elif st["stock"] < necesita[inv]:
                        return {"ok": False, "error": f"{quedan_txt(st['stock']).capitalize()} de «{nombre}» en el inventario"
                                                      + (": otra persona lo acaba de vender." if st["stock"] < 1 else ".")
                                                      + " Si hay más, corrige el stock en Inventario antes de venderlo.",
                                "quedan": st["stock"]}
                lineas.append((origen, prod["id"], nombre, cant, prod["precio"], precio, inv))
                subtotal += precio * cant
            try:
                descuento = round(float(descuento or 0), 2)
            except (TypeError, ValueError):
                return {"ok": False, "error": "El descuento no es un número válido"}
            if descuento < 0 or descuento >= subtotal:
                return {"ok": False, "error": "El descuento debe ser menor que el total de la venta"}
            total = round(subtotal - descuento, 2)
            vid = rc.execute("INSERT INTO ventas (fecha, subtotal, descuento, total, metodo_pago, nota, dispositivo_id) VALUES (?,?,?,?,?,?,?)",
                             (cuando, round(subtotal, 2), descuento, total, metodo, nota or "", _did())).lastrowid
            for origen, pid, nombre, cant, lista, precio, inv in lineas:
                rc.execute("""INSERT INTO venta_items (venta_id, origen, producto_id, nombre, cantidad, precio_lista, precio_unit, subtotal, descontado_id)
                              VALUES (?,?,?,?,?,?,?,?,?)""", (vid, origen, pid, nombre, cant, lista, precio, round(precio * cant, 2), inv))
                if inv:
                    con.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?", (cant, ahora(), inv))
        self.cambios_ventas += 1
        self.cambios += 1
        return {"ok": True, "id": vid, "total": total}

    @una_escritura_a_la_vez
    def rapido_anular_venta(self, vid: int):
        with conectar_rapido() as rc:
            v = rc.execute("SELECT * FROM ventas WHERE id=?", (int(vid),)).fetchone()
            if not v or v["anulada"]:
                return {"ok": False, "error": "La venta no existe o ya está anulada"}
            if v["principal_id"]:
                return {"ok": False, "error": f"Ya se pasó al inventario principal (venta #{v['principal_id']}): anúlala en Ventas"}
            with conectar() as con:
                for i in rc.execute("SELECT descontado_id, cantidad FROM venta_items WHERE venta_id=? AND descontado_id IS NOT NULL", (v["id"],)).fetchall():
                    con.execute("UPDATE productos SET stock = stock + ?, actualizado=? WHERE id=?", (i["cantidad"], ahora(), i["descontado_id"]))
            rc.execute("UPDATE ventas SET anulada=1 WHERE id=?", (v["id"],))
        self._log("anulada", f"Se anuló la venta rápida #{v['id']} de {dinero_txt(v['total'])} (del {v['fecha'][:10]})", "rapido")
        self.cambios_ventas += 1
        self.cambios += 1
        return {"ok": True}

    @staticmethod
    def _r_ventas(rc, where="1=1", args=(), limite=500):
        ventas = filas(rc.execute(f"SELECT * FROM ventas WHERE {where} ORDER BY fecha DESC, id DESC LIMIT ?", (*args, int(limite))))
        anuladas = set()
        ids = [v["principal_id"] for v in ventas if v["principal_id"]]
        if ids:
            with conectar() as con:
                anuladas = {r[0] for r in con.execute(
                    f"SELECT id FROM ventas WHERE anulada = 1 AND id IN ({','.join('?' * len(ids))})", ids)}
        nombres = Api._nombres_celulares() if any(v.get("dispositivo_id") for v in ventas) else {}
        for v in ventas:
            v["quien"] = f"{nombres.get(v['dispositivo_id'], 'Celular')} (celular)" if v.get("dispositivo_id") else ""
            v["items"] = filas(rc.execute("SELECT * FROM venta_items WHERE venta_id=? ORDER BY id", (v["id"],)))
            v["extraida"] = bool(v["principal_id"])
            v["anulada_principal"] = v["principal_id"] in anuladas   # se anuló después en Ventas
        return ventas

    def rapido_ventas(self, q: str = "", limite: int = 100):
        tokens = normalizar(q).split()
        with conectar_rapido() as rc:
            ventas = self._r_ventas(rc, limite=2000 if tokens else limite)
        if tokens:
            ventas = [v for v in ventas if venta_coincide(q, v)][:int(limite)]
        return ventas

    def rapido_resumen(self, periodo: str = "dia", ref: str | None = None):
        desde, hasta, etiqueta, _ = rango_periodo(periodo, ref)
        with conectar_rapido() as rc:
            ventas = self._r_ventas(rc, "fecha >= ? AND fecha < ? AND anulada = 0", (desde, hasta), 100000)
            registrados = rc.execute("SELECT COUNT(*) FROM productos WHERE creado >= ? AND creado < ?", (desde, hasta)).fetchone()[0]
            prod_pend = rc.execute("SELECT COUNT(*) FROM productos WHERE (activo = 1 OR id IN (SELECT i.producto_id FROM venta_items i JOIN ventas v ON v.id = i.venta_id WHERE i.origen = 'rapido' AND v.anulada = 0 AND v.principal_id IS NULL)) AND principal_id IS NULL").fetchone()[0]
            vent_pend = rc.execute("SELECT COUNT(*) FROM ventas WHERE anulada=0 AND principal_id IS NULL").fetchone()[0]
        total = sum(v["total"] for v in ventas)
        metodos, top, dias = {}, {}, {}
        for v in ventas:
            m = metodos.setdefault(v["metodo_pago"], {"metodo": v["metodo_pago"], "total": 0.0, "ventas": 0})
            m["total"] += v["total"]; m["ventas"] += 1
            d = dias.setdefault(v["fecha"][:10], {"fecha": v["fecha"][:10], "total": 0.0, "ventas": 0})
            d["total"] += v["total"]; d["ventas"] += 1
            for i in v["items"]:
                t = top.setdefault((i["origen"], i["producto_id"]), {"nombre": i["nombre"], "unidades": 0, "total": 0.0})
                t["unidades"] += i["cantidad"]; t["total"] += i["subtotal"]
        r2 = lambda xs: [{**x, "total": round(x["total"], 2)} for x in xs]
        return {"periodo": periodo, "etiqueta": etiqueta, "desde": desde, "hasta": hasta,
                "totales": {"ventas": len(ventas), "total": round(total, 2), "unidades": sum(i["cantidad"] for v in ventas for i in v["items"]),
                            "descuentos": round(sum(v["descuento"] for v in ventas), 2),
                            "ticket": round(total / len(ventas), 2) if ventas else 0.0, "registrados": registrados},
                "metodos": r2(sorted(metodos.values(), key=lambda m: -m["total"])),
                "top": r2(sorted(top.values(), key=lambda t: (-t["unidades"], -t["total"]))[:10]),
                "dias": r2(sorted(dias.values(), key=lambda d: d["fecha"])),
                "pendientes": {"productos": prod_pend, "ventas": vent_pend}}

    def rapido_registro(self, periodo: str = "mes", ref: str | None = None):
        """Bitácora por día: qué se registró y qué se vendió (en Rápido y en Ventas), con la plata separada
        en efectivo y transferencias. Los abonos de apartados cuentan el día en que se recibieron; la venta
        que nace al entregar un apartado no vuelve a sumar (su plata ya entró en los abonos)."""
        desde, hasta, etiqueta, _ = rango_periodo(periodo, ref)
        with conectar_rapido() as rc, conectar() as con:
            prods = self._r_productos(rc, con, "creado >= ? AND creado < ?", (desde, hasta))
            ventas = self._r_ventas(rc, "fecha >= ? AND fecha < ?", (desde, hasta), 100000)
            principales = filas(con.execute(   # las que vinieron de Rápido ya salen como rápidas
                "SELECT * FROM ventas WHERE fecha >= ? AND fecha < ? AND rapido_id IS NULL ORDER BY fecha DESC, id DESC", (desde, hasta)))
            for v in principales:
                v["items"] = filas(con.execute("SELECT nombre, cantidad, precio_unit, subtotal FROM venta_items WHERE venta_id=?", (v["id"],)))
            pend_ventas = {r[0] for r in rc.execute("SELECT id FROM ventas WHERE anulada=0 AND principal_id IS NULL")}
            # productos rápidos sin pasar (con su fecha): las ventas de un día pueden usar productos registrados otro día
            sin_pasar = {r[0]: r[1] for r in rc.execute("SELECT id, creado FROM productos WHERE principal_id IS NULL")}
            caja = filas(con.execute("SELECT fecha, caja, sobrante, sobrante_cuenta FROM dia_caja WHERE fecha >= ? AND fecha < ?",
                                     (desde[:10], hasta[:10])))
        abonos = self._abonos_entre(desde, hasta)
        gastos = self.gastos_entre(desde, hasta)
        dias = {}
        def dia(f):
            return dias.setdefault(f[:10], {"fecha": f[:10], "productos": [], "ventas": [], "principales": [], "abonos": [],
                                            "total": 0.0, "n_ventas": 0, "efectivo": 0.0, "transferencias": 0.0,
                                            "gastos": [], "gastado": 0.0, "caja": None, "sobrante": 0.0, "sobrante_efectivo": 0.0, "sobrante_cuenta": 0.0,
                                            "por_pasar": {"productos": 0, "ventas": 0}, "_prods": {}})
        def plata(d, monto, metodo):
            d["efectivo" if metodo == "Efectivo" else "transferencias"] += monto
        for p in prods:
            d = dia(p["creado"]); d["productos"].append(p)
            if not p["extraido"] and (p["activo"] or p["pendientes"]):
                d["_prods"][p["id"]] = p["creado"]
        for v in ventas:
            d = dia(v["fecha"]); d["ventas"].append(v)
            if not v["anulada"]:
                d["n_ventas"] += 1
                if v["metodo_pago"] != METODO_APARTADO:
                    plata(d, v["total"], v["metodo_pago"])
                if v["id"] in pend_ventas:
                    d["por_pasar"]["ventas"] += 1
                    for i in v["items"]:
                        if i["origen"] == "rapido" and i["producto_id"] in sin_pasar:
                            d["_prods"][i["producto_id"]] = sin_pasar[i["producto_id"]]
        for v in principales:
            d = dia(v["fecha"]); d["principales"].append(v)
            if not v["anulada"]:
                d["n_ventas"] += 1
                if (v["metodo_pago"] or "Efectivo") != METODO_APARTADO:
                    plata(d, v["total"], v["metodo_pago"] or "Efectivo")
        for b in abonos:
            d = dia(b["fecha"]); d["abonos"].append(b)
            plata(d, b["monto"], b["metodo"])
        for g in gastos:
            d = dia(g["fecha"]); d["gastos"].append(g)
            d["gastado"] += g["monto"]
        for c in caja:
            if c["caja"] is None and not c["sobrante"] and not c["sobrante_cuenta"]:
                continue
            d = dia(c["fecha"])
            d["caja"] = c["caja"]
            d["sobrante_efectivo"], d["sobrante_cuenta"] = c["sobrante"] or 0.0, c["sobrante_cuenta"] or 0.0
            d["efectivo"] += d["sobrante_efectivo"]        # el sobrante en efectivo es efectivo del día
            d["transferencias"] += d["sobrante_cuenta"]    # el de la cuenta bancaria, de transferencias
        for d in dias.values():
            prods = d.pop("_prods")
            d["por_pasar"]["productos"] = len(prods)
            # para pasar el día: los productos van desde el más viejo que usan sus ventas hasta ese día
            fechas = [f[:10] for f in prods.values()] + [d["fecha"]]
            d["por_pasar"].update(desde=min(fechas), hasta=max(fechas), ids=sorted(prods))
            d["efectivo"], d["transferencias"] = round(d["efectivo"], 2), round(d["transferencias"], 2)
            d["sobrante"] = round(d["sobrante_efectivo"] + d["sobrante_cuenta"], 2)
            d["total"] = round(d["efectivo"] + d["transferencias"], 2)   # ya incluye los sobrantes: cuentan como vendido
            d["gastado"] = round(d["gastado"], 2)
            d["queda"] = round(d["total"] - d["gastado"], 2)   # lo que entró menos lo que se gastó
        return {"etiqueta": etiqueta, "desde": desde, "hasta": hasta, "dias": sorted(dias.values(), key=lambda d: d["fecha"], reverse=True)}

    def guardar_dia_caja(self, fecha: str, campo: str, valor=None):
        """Ventas por día: anota el efectivo que había en caja o el sobrante de ese día. Vacío = se borra."""
        if campo not in ("caja", "sobrante", "sobrante_cuenta"):
            return {"ok": False, "error": "Campo inválido"}
        try:
            f = dt.date.fromisoformat(str(fecha)[:10])
        except ValueError:
            return {"ok": False, "error": "Fecha inválida"}
        if f > dt.date.today():
            return {"ok": False, "error": "No se puede anotar un día que todavía no llega"}
        texto = "" if valor is None or isinstance(valor, bool) else str(valor).strip().replace("$", "").replace(" ", "")
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", texto):   # 150.000 o 150,000 (miles)
            texto = re.sub(r"[.,]", "", texto)
        if texto == "":
            monto = None
        else:
            try:
                monto = float(texto.replace(",", "."))
            except ValueError:
                return {"ok": False, "error": "Escribe solo el número, por ejemplo 150000"}
            if not (0 <= monto <= 1e9):
                return {"ok": False, "error": "Revisa el monto"}
        nombre = {"caja": "Caja", "sobrante": "Sobrante en efectivo", "sobrante_cuenta": "Sobrante en cuenta"}[campo]
        with conectar() as con:
            con.execute("INSERT OR IGNORE INTO dia_caja (fecha) VALUES (?)", (f.isoformat(),))
            nuevo = monto if campo == "caja" else (monto or 0.0)
            con.execute(f"UPDATE dia_caja SET {campo}=?, actualizado=?, quien=? WHERE fecha=?", (nuevo, ahora(), quien_txt(), f.isoformat()))
            self._log("caja", f"{nombre} del {f.isoformat()}: " + (dinero_txt(monto) if monto is not None else "se borró"), "", con)
        self.cambios_ventas += 1
        return {"ok": True}

    # ---------- extraer lo rápido al inventario principal
    @staticmethod
    def _rango_fechas(desde, hasta):
        try:
            d = dt.date.fromisoformat(desde) if desde else dt.date(2000, 1, 1)
            h = dt.date.fromisoformat(hasta) if hasta else dt.date.today()
        except ValueError:
            raise ValueError("Fecha inválida")
        if h < d:
            d, h = h, d
        return d.isoformat(), (h + dt.timedelta(days=1)).isoformat()

    def extraccion_productos(self, desde: str = "", hasta: str = "", incluir_extraidos: bool = False):
        """Productos rápidos registrados entre dos fechas (inclusive), con lo que ya se vendió de cada uno."""
        d, h = self._rango_fechas(desde, hasta)
        with conectar_rapido() as rc, conectar() as con:
            prods = self._r_productos(rc, con, "(activo = 1 OR id IN (SELECT i.producto_id FROM venta_items i JOIN ventas v ON v.id = i.venta_id WHERE i.origen = 'rapido' AND v.anulada = 0 AND v.principal_id IS NULL)) AND creado >= ? AND creado < ?" +
                                      ("" if incluir_extraidos else " AND principal_id IS NULL"), (d, h))
            principal = self._productos_con_refs(con)
        clave = lambda tipo, refs: (normalizar(" ".join(str(tipo).split())), tuple(sorted(normalizar(" ".join(str(x).split())) for x in refs)))
        por_clave, por_nombre = {}, {}
        for p in principal:
            por_clave.setdefault(clave(p["tipo"], p["refs"]), p["id"])
            por_nombre.setdefault(normalizar(p["nombre_completo"]), p["id"])
        for r in prods:  # mismo tipo y referencias (o mismo nombre) que uno del inventario → sumarlo a ese
            r["sugerido"] = (por_clave.get(clave(r["tipo"], r["refs"])) or por_nombre.get(normalizar(r["nombre"]))
                             or next((p["id"] for p in principal if self._es_el_mismo(r, p)), None))
        return {"productos": prods, "desde": d, "hasta": (dt.date.fromisoformat(h) - dt.timedelta(days=1)).isoformat()}

    def extraer_productos(self, lista: list):
        """Pasa productos rápidos al inventario principal.
        Cada elemento: {id, costo (obligatorio), disponible (lo que queda hoy), y
        principal_id para sumarlo a un producto existente, o tipo/refs/precio para crearlo}.
        Entran disponible + ya vendidos (fechados el día del registro rápido) y luego se pasan
        sus ventas, así el stock queda en lo disponible y los reportes cuadran."""
        if not lista:
            return {"ok": False, "error": "Elige al menos un producto"}
        with conectar_rapido() as rc:
            rps = {r["id"]: dict(r) for r in rc.execute("SELECT * FROM productos WHERE (activo = 1 OR id IN (SELECT i.producto_id FROM venta_items i JOIN ventas v ON v.id = i.venta_id WHERE i.origen = 'rapido' AND v.anulada = 0 AND v.principal_id IS NULL))")}
            vend = self._r_vendidos(rc)
        plan, claves = [], set()
        with conectar() as con:
            for it in lista:
                rp = rps.get(int(it.get("id") or 0))
                if not rp:
                    return {"ok": False, "error": "Uno de los productos ya no está en el inventario rápido"}
                nom = rp["nombre"]
                if rp["principal_id"]:
                    return {"ok": False, "error": f"«{nom}» ya se extrajo al inventario"}
                try:
                    costo = round(float(it.get("costo") or 0), 2)
                except (TypeError, ValueError):
                    costo = 0
                if costo <= 0:
                    return {"ok": False, "error": f"Escribe el precio del proveedor de «{nom}»"}
                try:
                    disponible = int(str(it.get("disponible", "")).strip())
                except ValueError:
                    return {"ok": False, "error": f"Escribe cuántas unidades quedan de «{nom}» (0 si se agotó)"}
                if disponible < 0:
                    return {"ok": False, "error": f"Las unidades de «{nom}» no pueden ser negativas"}
                vendidos = (vend.get(rp["id"]) or {}).get("pendientes") or 0
                if disponible + vendidos <= 0:
                    return {"ok": False, "error": f"«{nom}» no tiene ventas: escribe cuántas unidades hay"}
                try:
                    ubic = limpiar_ubicacion(it.get("ubicacion"))
                    foto = foto_jpeg(it.get("foto"))
                except ValueError as e:
                    return {"ok": False, "error": f"«{nom}»: {e}"}
                destino = int(it.get("principal_id") or 0)
                if destino:
                    if not con.execute("SELECT 1 FROM productos WHERE id=? AND activo=1", (destino,)).fetchone():
                        return {"ok": False, "error": f"El producto elegido para «{nom}» ya no existe"}
                    tipo, refs, precio = None, None, None
                else:
                    tipo = " ".join(str(it.get("tipo") or nom).split())
                    refs = [r for r in (it.get("refs") or []) if str(r).strip()]
                    try:
                        precio = round(float(it.get("precio") or rp["precio"]), 2)
                    except (TypeError, ValueError):
                        precio = rp["precio"]
                    clave = (normalizar(tipo), tuple(sorted(normalizar(r) for r in refs)))
                    fila = self._por_nombre(con, "tipos", tipo)
                    dup = fila and self._duplicado(con, fila["id"], refs)
                    if dup:
                        return {"ok": False, "error": f"«{dup['nombre_completo']}» ya existe en el inventario: elige «Sumar a» ese producto para «{nom}»"}
                    if clave in claves:
                        return {"ok": False, "error": f"Dos productos quedarían iguales («{tipo}»): cambia las referencias o súmalos al mismo"}
                    claves.add(clave)
                plan.append((rp, costo, disponible, vendidos, destino, tipo, refs, precio, ubic, foto))
        respaldo = self._respaldar("antes-de-extraer")
        if not respaldo:
            return {"ok": False, "error": "No se pudo guardar la copia de seguridad (¿disco lleno?). Por seguridad no se pasó nada."}
        enlazados, creados, sumados = {}, 0, 0
        log = {"creados": [], "entradas": [], "costos_previos": {}, "ubic_previas": {}, "rapidos": [], "ventas": [],
               "archivos": [], "entrada_max": self._entrada_max()}
        with conectar() as con:   # para que deshacer borre también los tipos y referencias que nacieron aquí
            log["tipo_max"] = con.execute("SELECT COALESCE(MAX(id), 0) FROM tipos").fetchone()[0]
            log["ref_max"] = con.execute("SELECT COALESCE(MAX(id), 0) FROM referencias").fetchone()[0]
        error = None
        res = {"importadas": 0, "omitidas": []}
        try:
            for rp, costo, disponible, vendidos, destino, tipo, refs, precio, ubic, foto in plan:
                if destino:
                    pid = destino
                    with conectar() as con:
                        previo = con.execute("SELECT costo, ubicacion FROM productos WHERE id=?", (pid,)).fetchone()
                        log["costos_previos"][str(pid)] = previo["costo"]
                        if ubic and not previo["ubicacion"]:   # al sumar: solo se pone si no tenía ubicación
                            log["ubic_previas"][str(pid)] = previo["ubicacion"] or ""
                            con.execute("UPDATE productos SET ubicacion=? WHERE id=?", (ubic, pid))
                    sumados += 1
                else:
                    r = self.guardar_producto({"tipo": tipo, "refs": refs, "costo": costo, "precio": precio, "stock_min": 0,
                                               "ubicacion": ubic})
                    if not r["ok"]:
                        error = f"«{rp['nombre']}»: {r['error']}"
                        break
                    pid = r["id"]
                    log["creados"].append(pid)
                    creados += 1
                    if foto:
                        nombre = f"{pid}_{uuid.uuid4().hex[:8]}.jpg"
                        FOTOS_DIR.mkdir(parents=True, exist_ok=True)
                        (FOTOS_DIR / nombre).write_bytes(foto)
                        log["archivos"].append(nombre)
                        with conectar() as con:
                            con.execute("UPDATE productos SET foto=? WHERE id=?", (nombre, pid))
                nota = "Desde Rápido" + (f" · {vendidos} ya vendido{'s' if vendidos != 1 else ''} allí" if vendidos else "")
                with conectar() as con:
                    log["entradas"].append(self._entrada(con, pid, disponible + vendidos, costo, nota, fecha=rp["creado"]))
                    con.execute("UPDATE productos SET costo=? WHERE id=?", (costo, pid))
                with conectar_rapido() as rc:
                    rc.execute("UPDATE productos SET principal_id=?, extraido_en=? WHERE id=?", (pid, ahora(), rp["id"]))
                log["rapidos"].append(rp["id"])
                enlazados[rp["id"]] = pid
            # sus ventas pasan solas (las que ya tienen todos sus productos en el inventario principal)
            if enlazados and not error:
                with conectar_rapido() as rc:
                    ids = [r[0] for r in rc.execute(
                        f"""SELECT DISTINCT v.id FROM ventas v JOIN venta_items i ON i.venta_id = v.id
                            WHERE v.anulada = 0 AND v.principal_id IS NULL AND i.origen = 'rapido'
                              AND i.producto_id IN ({",".join("?" * len(enlazados))}) ORDER BY v.fecha, v.id""", list(enlazados))]
                if ids:
                    res = self._pasar_ventas(ids, log)
        except Exception as e:   # cualquier falla a la mitad (disco, base bloqueada…): todo vuelve a como estaba
            error = f"Falló a la mitad ({e.__class__.__name__}: {e})"
        if error:
            return self._volver_atras(respaldo, log, error)
        if log["rapidos"] or log["ventas"]:
            partes = [f"{creados} nuevo{'s' if creados != 1 else ''}" if creados else "",
                      f"{sumados} sumado{'s' if sumados != 1 else ''}" if sumados else "",
                      f"{len(log['ventas'])} venta{'s' if len(log['ventas']) != 1 else ''}" if log["ventas"] else ""]
            self._anotar_extraccion("productos", " · ".join(x for x in partes if x), log)
        self.cambios += 1
        return {"ok": True, "creados": creados, "sumados": sumados, "ventas": res["importadas"],
                "ventas_pendientes": len(res["omitidas"]), "omitidas": res["omitidas"], "ids": list(enlazados.values())}

    # ---------- unificar: un producto de Rápido que resulta ser uno del inventario
    @staticmethod
    def _es_el_mismo(rp, p):
        """¿El producto rápido `rp` es el producto del inventario `p`? Mismo tipo y todas sus referencias
        están en las del inventario (vidrio A15 ⊂ vidrio A15, A25, G30), o el mismo nombre completo."""
        n = lambda x: normalizar(" ".join(str(x).split()))
        if n(rp["nombre"]) == n(p["nombre_completo"]):
            return True
        if n(rp["tipo"]) != n(p["tipo"]):
            return False
        r_refs, p_refs = {n(x) for x in rp["refs"]}, {n(x) for x in p["refs"]}
        return r_refs <= p_refs if r_refs else not p_refs

    def candidatos_unificar(self, pid: int):
        """Productos de Rápido aún sin pasar que son este producto del inventario (para no tener dos iguales)."""
        with conectar_rapido() as rc, conectar() as con:
            ps = self._productos_con_refs(con, "p.id = ? AND p.activo = 1", (int(pid),))
            if not ps:
                return []
            libres = self._r_productos(rc, con, "principal_id IS NULL AND (activo = 1 OR id IN (SELECT i.producto_id FROM venta_items i "
                                                "JOIN ventas v ON v.id = i.venta_id WHERE i.origen = 'rapido' AND v.anulada = 0))")
        return [{"id": r["id"], "nombre": r["nombre"], "precio": r["precio"], "pendientes": r["pendientes"],
                 "ventas_pendientes": r["ventas_pendientes"], "creado": r["creado"]}
                for r in libres if self._es_el_mismo(r, ps[0])]

    def unificar_rapido(self, pid: int, ids: list, stock_contado: bool = True):
        """Une productos de Rápido al producto `pid` del inventario y pasa sus ventas a Ventas.
        `stock_contado`: el stock del inventario se contó DESPUÉS de esas ventas (producto recién creado),
        así que primero entran las unidades ya vendidas y al pasar las ventas el stock queda igual."""
        pid = int(pid)
        cands = {c["id"]: c for c in self.candidatos_unificar(pid)}
        elegidos = [cands.get(int(i)) for i in ids or []]
        if not elegidos or None in elegidos:
            return {"ok": False, "error": "Esos productos de Rápido ya no se pueden unir a este"}
        with conectar() as con:
            costo = con.execute("SELECT costo FROM productos WHERE id=?", (pid,)).fetchone()["costo"]
        respaldo = self._respaldar("antes-de-unificar")
        if not respaldo:
            return {"ok": False, "error": "No se pudo guardar la copia de seguridad (¿disco lleno?). Por seguridad no se unió nada."}
        log = {"creados": [], "entradas": [], "costos_previos": {str(pid): costo}, "rapidos": [], "ventas": [], "archivos": [], "entrada_max": self._entrada_max()}
        res = {"importadas": 0, "omitidas": []}
        try:
            for c in elegidos:
                with conectar_rapido() as rc:
                    sin_desc = rc.execute("""SELECT COALESCE(SUM(i.cantidad), 0) FROM venta_items i JOIN ventas v ON v.id = i.venta_id
                                             WHERE i.origen = 'rapido' AND i.producto_id = ? AND v.anulada = 0
                                               AND v.principal_id IS NULL AND i.descontado_id IS NULL""", (c["id"],)).fetchone()[0]
                if stock_contado and sin_desc:
                    with conectar() as con:
                        log["entradas"].append(self._entrada(con, pid, sin_desc, costo,
                                                             f"Unificado desde Rápido · {sin_desc} ya vendido{'s' if sin_desc != 1 else ''} allí",
                                                             fecha=c["creado"]))
                with conectar_rapido() as rc:
                    rc.execute("UPDATE productos SET principal_id=?, extraido_en=? WHERE id=?", (pid, ahora(), c["id"]))
                log["rapidos"].append(c["id"])
            with conectar_rapido() as rc:
                vids = [r[0] for r in rc.execute(
                    f"""SELECT DISTINCT v.id FROM ventas v JOIN venta_items i ON i.venta_id = v.id
                        WHERE v.anulada = 0 AND v.principal_id IS NULL AND i.origen = 'rapido'
                          AND i.producto_id IN ({",".join("?" * len(log["rapidos"]))}) ORDER BY v.fecha, v.id""", log["rapidos"])]
            if vids:
                res = self._pasar_ventas(vids, log)
        except Exception as e:
            return self._volver_atras(respaldo, log, f"Falló a la mitad ({e.__class__.__name__}: {e})")
        if log["rapidos"]:
            n = len(log["rapidos"])
            self._anotar_extraccion("productos", f"{n} unificado{'s' if n != 1 else ''}" +
                                    (f" · {len(log['ventas'])} venta{'s' if len(log['ventas']) != 1 else ''}" if log["ventas"] else ""), log)
        return {"ok": True, "unificados": len(log["rapidos"]), "ventas": res["importadas"], "omitidas": res["omitidas"]}

    def _revisar_venta_rapida(self, rc, con, v):
        """¿Se puede pasar esta venta rápida al principal? → (lineas, motivo)."""
        enlace = {r["id"]: r["principal_id"] for r in rc.execute("SELECT id, principal_id FROM productos")}
        lineas, necesita = [], {}
        for i in v["items"]:
            pid = i.get("descontado_id") or (i["producto_id"] if i["origen"] == "principal" else enlace.get(i["producto_id"]))
            if not pid:
                return None, f"Falta extraer «{i['nombre']}» al inventario"
            prods = self._productos_con_refs(con, "p.id = ? AND p.activo = 1", (pid,))
            if not prods:
                return None, f"«{i['nombre']}» ya no está en el inventario"
            if i.get("descontado_id"):     # su stock ya salió al venderlo en Rápido
                lineas.append((i, prods[0]))
                continue
            necesita[pid] = necesita.get(pid, 0) + i["cantidad"]
            if prods[0]["stock"] < necesita[pid]:
                return None, f"Stock insuficiente de «{prods[0]['nombre_completo']}» (quedan {prods[0]['stock']})"
            lineas.append((i, prods[0]))
        return lineas, None

    def extraccion_ventas(self, desde: str = "", hasta: str = "", incluir_extraidas: bool = False):
        d, h = self._rango_fechas(desde, hasta)
        with conectar_rapido() as rc, conectar() as con:
            ventas = self._r_ventas(rc, "anulada = 0 AND fecha >= ? AND fecha < ?" +
                                    ("" if incluir_extraidas else " AND principal_id IS NULL"), (d, h), 100000)
            for v in ventas:
                if not v["extraida"]:
                    lineas, motivo = self._revisar_venta_rapida(rc, con, v)
                    v["lista"], v["motivo"] = lineas is not None, motivo
        return {"ventas": ventas, "desde": d, "hasta": (dt.date.fromisoformat(h) - dt.timedelta(days=1)).isoformat()}

    def extraer_ventas(self, ids: list, solo_listas: bool = False):
        """Pasa ventas rápidas al principal con su fecha original (y su comprobante); descuentan stock y quedan en reportes."""
        if not ids:
            return {"ok": False, "error": "Elige al menos una venta"}
        respaldo = self._respaldar("antes-de-extraer-ventas")
        if not respaldo:
            return {"ok": False, "error": "No se pudo guardar la copia de seguridad (¿disco lleno?). Por seguridad no se pasó nada."}
        log = {"creados": [], "entradas": [], "costos_previos": {}, "rapidos": [], "ventas": [], "archivos": [], "entrada_max": self._entrada_max()}
        try:
            res = self._pasar_ventas(ids, log)
        except Exception as e:
            return self._volver_atras(respaldo, log, f"Falló a la mitad ({e.__class__.__name__}: {e})")
        if log["ventas"]:
            n = len(log["ventas"])
            self._anotar_extraccion("ventas", f"{n} venta{'s' if n != 1 else ''}", log)
        return res

    def _pasar_ventas(self, ids, log):
        importadas, omitidas = 0, []
        with conectar_rapido() as rc:
            ventas = self._r_ventas(rc, f"id IN ({','.join('?' * len(ids))}) AND anulada = 0 AND principal_id IS NULL",
                                    [int(x) for x in ids], 100000)
        ventas.sort(key=lambda v: (v["fecha"], v["id"]))
        for v in ventas:
            with conectar_rapido() as rc, conectar() as con:
                ya = con.execute("SELECT id FROM ventas WHERE rapido_id=?", (v["id"],)).fetchone()
                if ya:  # ya estaba (p. ej. se cortó a mitad): solo marcarla
                    rc.execute("UPDATE ventas SET principal_id=?, extraida_en=? WHERE id=?", (ya["id"], ahora(), v["id"]))
                    continue
                lineas, motivo = self._revisar_venta_rapida(rc, con, v)
                if lineas is None:
                    omitidas.append({"id": v["id"], "motivo": motivo})
                    continue
                costo = sum(p["costo"] * i["cantidad"] for i, p in lineas)
                nota = f"Desde Rápido #{v['id']}" + (f" · {v['nota']}" if v["nota"] else "")
                nid = con.execute("""INSERT INTO ventas (fecha, total, costo, nota, metodo_pago, descuento, rapido_id, dispositivo_id)
                                     VALUES (?,?,?,?,?,?,?,?)""",
                                  (v["fecha"], v["total"], round(costo, 2), nota, v["metodo_pago"], v["descuento"], v["id"],
                                   v.get("dispositivo_id"))).lastrowid
                for i, p in lineas:
                    con.execute("""INSERT INTO venta_items (venta_id, producto_id, nombre, cantidad, precio_unit, costo_unit, subtotal)
                                   VALUES (?,?,?,?,?,?,?)""", (nid, p["id"], p["nombre_completo"], i["cantidad"], i["precio_unit"], p["costo"], i["subtotal"]))
                    if i.get("descontado_id"):
                        log.setdefault("predescontados", []).append([nid, p["id"], i["cantidad"]])
                    else:
                        con.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?", (i["cantidad"], ahora(), p["id"]))
                if v.get("comprobante") and (FOTOS_DIR / v["comprobante"]).is_file():
                    copia = f"venta{nid}_{uuid.uuid4().hex[:8]}.jpg"   # copia propia: cambiarla en Ventas no borra la de Rápido
                    (FOTOS_DIR / copia).write_bytes((FOTOS_DIR / v["comprobante"]).read_bytes())
                    con.execute("UPDATE ventas SET comprobante=? WHERE id=?", (copia, nid))
                    log["archivos"].append(copia)
                con.commit()
                rc.execute("UPDATE ventas SET principal_id=?, extraida_en=? WHERE id=?", (nid, ahora(), v["id"]))
                log["ventas"].append([v["id"], nid])
                importadas += 1
        if importadas:
            self.cambios_ventas += 1
        return {"ok": True, "importadas": importadas, "omitidas": omitidas}

    # ---------- copia de seguridad, bitácora y deshacer
    def _respaldar(self, motivo: str):
        """Copia las dos bases antes de algo grande. Se guardan las 15 últimas en datos/respaldos."""
        try:
            destino = DATA_DIR / "respaldos" / f"{dt.datetime.now():%Y-%m-%d_%H%M%S}_{motivo}"
            destino.mkdir(parents=True, exist_ok=True)
            for origen, nombre in ((conectar, "inventario.db"), (conectar_rapido, "rapido.db")):
                fuente = origen()
                copia = sqlite3.connect(destino / nombre)
                with copia:
                    fuente.backup(copia)
                copia.close()
                fuente.close()
            viejas = sorted((DATA_DIR / "respaldos").iterdir())[:-15]
            for d in viejas:
                for f in d.iterdir():
                    f.unlink(missing_ok=True)
                d.rmdir()
            return destino
        except OSError:
            return None   # sin espacio o sin permiso: no impedir el trabajo

    def _volver_atras(self, respaldo, log, error):
        """Algo falló a la mitad: las dos bases vuelven a la copia hecha justo antes y se borran las fotos nuevas."""
        try:
            for destino, nombre in ((conectar, "inventario.db"), (conectar_rapido, "rapido.db")):
                copia = sqlite3.connect(respaldo / nombre)
                viva = destino()
                with viva:
                    copia.backup(viva)
                viva.close()
                copia.close()
            for f in log.get("archivos", []):
                (FOTOS_DIR / f).unlink(missing_ok=True)
            restaurado = True
        except Exception:
            restaurado = False
        self.cambios += 1
        self.cambios_ventas += 1
        if restaurado:
            return {"ok": False, "error": f"{error}. No se cambió nada: todo quedó como estaba.", "restaurado": True}
        return {"ok": False, "parcial": True,
                "error": f"{error}. Quedó a medias: usa «Deshacer» o la copia de seguridad en datos/respaldos/{respaldo.name}"}

    @staticmethod
    def _entrada_max():
        with conectar() as con:
            return con.execute("SELECT COALESCE(MAX(id), 0) FROM entradas").fetchone()[0]

    def _anotar_extraccion(self, clase, resumen, log):
        with conectar_rapido() as rc:
            rc.execute("INSERT INTO extracciones (fecha, clase, resumen, datos) VALUES (?,?,?,?)",
                       (ahora(), clase, resumen, json.dumps(log)))

    def ultima_extraccion(self):
        with conectar_rapido() as rc:
            r = rc.execute("SELECT id, fecha, clase, resumen FROM extracciones WHERE deshecha = 0 ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def deshacer_extraccion(self):
        """Deshace la última extracción: borra lo que creó en el inventario y todo vuelve a quedar «por pasar» en Rápido.
        Solo si después no hubo otros movimientos con esos productos."""
        with conectar_rapido() as rc:
            e = rc.execute("SELECT * FROM extracciones WHERE deshecha = 0 ORDER BY id DESC LIMIT 1").fetchone()
        if not e:
            return {"ok": False, "error": "No hay ninguna extracción para deshacer"}
        log = json.loads(e["datos"])
        if e["clase"] == "descuento":
            return self._deshacer_descuento(e, log)
        ventas = [nid for _, nid in log["ventas"]]
        with conectar() as con:
            q = lambda xs: ",".join("?" * len(xs)) or "-1"   # lista vacía: un id que nunca existe
            # ¿hubo movimientos propios después? (ventas o entradas de esos productos que no vienen de esta extracción)
            pids = set(log["creados"]) | {int(k) for k in log["costos_previos"]}
            if pids:
                otra_venta = con.execute(
                    f"""SELECT 1 FROM venta_items WHERE producto_id IN ({q(pids)}) AND venta_id NOT IN ({q(ventas)}) AND venta_id IN
                        (SELECT id FROM ventas WHERE fecha >= ?) LIMIT 1""", [*pids, *ventas, e["fecha"]]).fetchone()
                # entradas hechas después: las de id mayor al último que había al extraer (bitácoras viejas: el mayor propio)
                tope = log.get("entrada_max", max(log["entradas"] or [0]))
                otra_entrada = con.execute(
                    f"SELECT 1 FROM entradas WHERE producto_id IN ({q(pids)}) AND id NOT IN ({q(log['entradas'])}) AND id > ? LIMIT 1",
                    [*pids, *log["entradas"], tope]).fetchone()
                if otra_venta or otra_entrada:
                    return {"ok": False, "error": "Después de pasarlos ya hubo ventas o entradas con esos productos en el inventario. "
                                                 "Corrígelo a mano (Stock o anular la venta) para no descuadrar."}
            self._respaldar("antes-de-deshacer")
            pre = {}
            for nid, pid, cant in log.get("predescontados", []):
                pre[(nid, pid)] = pre.get((nid, pid), 0) + cant
            sin_descuento = []   # ventas que se anularon en Ventas: su stock ya volvió, en Rápido ya no está descontado
            for nid in ventas:
                v = con.execute("SELECT anulada FROM ventas WHERE id=?", (nid,)).fetchone()
                if v and not v["anulada"]:
                    for it in con.execute("SELECT producto_id, cantidad FROM venta_items WHERE venta_id=?", (nid,)).fetchall():
                        devolver = it["cantidad"] - pre.pop((nid, it["producto_id"]), 0)
                        con.execute("UPDATE productos SET stock = stock + ? WHERE id=?", (devolver, it["producto_id"]))
                elif v:
                    sin_descuento.append(nid)
                con.execute("DELETE FROM venta_items WHERE venta_id=?", (nid,))
                con.execute("DELETE FROM ventas WHERE id=?", (nid,))
            for eid in log["entradas"]:
                en = con.execute("SELECT producto_id, cantidad FROM entradas WHERE id=?", (eid,)).fetchone()
                if en:
                    con.execute("UPDATE productos SET stock = stock - ? WHERE id=?", (en["cantidad"], en["producto_id"]))
                    con.execute("DELETE FROM entradas WHERE id=?", (eid,))
            for pid, costo in log["costos_previos"].items():
                con.execute("UPDATE productos SET costo=? WHERE id=?", (costo, int(pid)))
            for pid, ubic in log.get("ubic_previas", {}).items():
                con.execute("UPDATE productos SET ubicacion=? WHERE id=?", (ubic, int(pid)))
            for pid in log["creados"]:
                foto = con.execute("SELECT foto FROM productos WHERE id=?", (pid,)).fetchone()
                con.execute("DELETE FROM producto_refs WHERE producto_id=?", (pid,))
                con.execute("DELETE FROM productos WHERE id=?", (pid,))
                if foto and foto["foto"]:
                    (FOTOS_DIR / foto["foto"]).unlink(missing_ok=True)
            if "tipo_max" in log:
                con.execute("DELETE FROM tipos WHERE id > ? AND id NOT IN (SELECT tipo_id FROM productos WHERE tipo_id IS NOT NULL)", (log["tipo_max"],))
                con.execute("DELETE FROM referencias WHERE id > ? AND id NOT IN (SELECT referencia_id FROM producto_refs)", (log["ref_max"],))
        for f in log["archivos"]:
            (FOTOS_DIR / f).unlink(missing_ok=True)
        with conectar_rapido() as rc:
            for rid in log["rapidos"]:
                rc.execute("UPDATE productos SET principal_id=NULL, extraido_en=NULL WHERE id=?", (rid,))
            for rvid, nid in log["ventas"]:
                rc.execute("UPDATE ventas SET principal_id=NULL, extraida_en=NULL WHERE id=?", (rvid,))
                if nid in sin_descuento:
                    rc.execute("UPDATE venta_items SET descontado_id=NULL WHERE venta_id=?", (rvid,))
            rc.execute("UPDATE extracciones SET deshecha=1 WHERE id=?", (e["id"],))
        self.cambios_ventas += 1
        return {"ok": True, "resumen": e["resumen"], "clase": e["clase"]}

    # ================================================================ DESCONTAR VENTAS RÁPIDAS VIEJAS
    # Antes, vender en Rápido un producto del inventario no tocaba el stock hasta pasar la venta.
    # Esto descuenta (una sola vez) lo que ya se vendió así y sigue en Rápido.
    def _por_descontar(self, rc, con):
        enlace = {r["id"]: r["principal_id"] for r in rc.execute("SELECT id, principal_id FROM productos")}
        filas_ = rc.execute("""SELECT i.id, i.origen, i.producto_id, i.nombre, i.cantidad, v.id AS venta_id, v.fecha
                               FROM venta_items i JOIN ventas v ON v.id = i.venta_id
                               WHERE v.anulada = 0 AND v.principal_id IS NULL AND i.descontado_id IS NULL
                               ORDER BY v.fecha, v.id""").fetchall()
        por_prod, solo_rapido = {}, 0
        for f in filas_:
            pid = f["producto_id"] if f["origen"] == "principal" else enlace.get(f["producto_id"])
            prod = self._productos_con_refs(con, "p.id = ? AND p.activo = 1", (pid,)) if pid else []
            if not prod:
                solo_rapido += f["cantidad"]   # producto solo de Rápido: no tiene stock que descontar
                continue
            g = por_prod.setdefault(pid, {"id": pid, "nombre": prod[0]["nombre_completo"], "stock": prod[0]["stock"],
                                          "unidades": 0, "items": [], "desde": f["fecha"][:10], "hasta": f["fecha"][:10]})
            g["unidades"] += f["cantidad"]
            g["items"].append(f["id"])
            g["hasta"] = f["fecha"][:10]
        for g in por_prod.values():
            g["alcanza"] = g["stock"] >= g["unidades"]
            g["queda"] = g["stock"] - g["unidades"]
        return sorted(por_prod.values(), key=lambda g: (g["alcanza"], g["nombre"])), solo_rapido

    def rapido_por_descontar(self):
        """Ventas rápidas (sin pasar) con productos del inventario a los que aún no se les descontó el stock."""
        with conectar_rapido() as rc, conectar() as con:
            prods, solo = self._por_descontar(rc, con)
        return {"productos": prods, "unidades": sum(g["unidades"] for g in prods), "solo_rapido": solo,
                "desde": min((g["desde"] for g in prods), default=None), "hasta": max((g["hasta"] for g in prods), default=None)}

    def rapido_descontar_pendientes(self, ids: list = None):
        """Descuenta del inventario lo vendido en Rápido que aún no se descontó. Cada línea se descuenta una sola vez
        (queda marcada). Si no alcanza el stock de un producto, ese no se toca: hay que contarlo y corregirlo."""
        respaldo = self._respaldar("antes-de-descontar")
        if not respaldo:
            return {"ok": False, "error": "No se pudo guardar la copia de seguridad (¿disco lleno?). Por seguridad no se descontó nada."}
        log = {"items": [], "productos": {}}
        omitidos = []
        # una sola transacción en cada base: si algo falla, `with` deshace lo que iba
        with conectar_rapido() as rc, conectar() as con:
            prods, _ = self._por_descontar(rc, con)
            elegir = {int(x) for x in ids} if ids else None
            for g in prods:
                if elegir is not None and g["id"] not in elegir:
                    continue
                if not g["alcanza"]:
                    omitidos.append({"nombre": g["nombre"], "stock": g["stock"], "unidades": g["unidades"]})
                    continue
                con.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?", (g["unidades"], ahora(), g["id"]))
                for iid in g["items"]:
                    rc.execute("UPDATE venta_items SET descontado_id=? WHERE id=? AND descontado_id IS NULL", (g["id"], iid))
                log["items"] += g["items"]
                log["productos"][str(g["id"])] = g["unidades"]
            con.commit()
        n = sum(log["productos"].values())
        if n:
            self._anotar_extraccion("descuento", f"Descontadas {n} unidad{'es' if n != 1 else ''} vendidas en Rápido", log)
            self.cambios += 1
        return {"ok": True, "unidades": n, "productos": len(log["productos"]), "omitidos": omitidos}

    def _deshacer_descuento(self, e, log):
        with conectar_rapido() as rc:
            q = ",".join("?" * len(log["items"])) or "-1"
            pasadas = rc.execute(f"""SELECT 1 FROM venta_items i JOIN ventas v ON v.id = i.venta_id
                                     WHERE i.id IN ({q}) AND (v.principal_id IS NOT NULL OR v.anulada = 1) LIMIT 1""", log["items"]).fetchone()
            if pasadas:
                return {"ok": False, "error": "Algunas de esas ventas ya se pasaron al inventario o se anularon: corrige el stock a mano."}
            self._respaldar("antes-de-deshacer")
            with conectar() as con:
                for pid, cant in log["productos"].items():
                    con.execute("UPDATE productos SET stock = stock + ?, actualizado=? WHERE id=?", (cant, ahora(), int(pid)))
            rc.execute(f"UPDATE venta_items SET descontado_id=NULL WHERE id IN ({q})", log["items"])
            rc.execute("UPDATE extracciones SET deshecha=1 WHERE id=?", (e["id"],))
        self.cambios += 1
        return {"ok": True, "resumen": e["resumen"], "clase": e["clase"]}

    # ================================================================ VENTAS JUNTAS (Ventas + Rápido)
    def ventas_todas(self, q: str = "", limite: int = 200):
        """Historial de Ventas con las ventas de Rápido que aún no se han pasado (origen «rapido», en naranja)."""
        principal = [{**v, "origen": "principal"} for v in self.listar_ventas(q, limite)]
        rapidas = [{**v, "origen": "rapido"} for v in self.rapido_ventas(q, limite) if not v["extraida"]]
        todas = principal + rapidas
        todas.sort(key=lambda v: (v["fecha"], v["id"]), reverse=True)
        return todas[:int(limite)]

    def _rapido_lineas(self, desde, hasta):
        """Ventas de Rápido sin pasar (sin las de apartados), con el costo que se conoce de cada línea."""
        with conectar_rapido() as rc, conectar() as con:
            ventas = self._r_ventas(rc, "anulada = 0 AND principal_id IS NULL AND fecha >= ? AND fecha < ?", (desde, hasta), 100000)
            costos_r = {r["id"]: r["costo"] for r in rc.execute("SELECT id, costo FROM productos")}
            enlace = {r["id"]: r["principal_id"] for r in rc.execute("SELECT id, principal_id FROM productos")}
            costos_p = {r["id"]: r["costo"] for r in con.execute("SELECT id, costo FROM productos")}
        ventas = [v for v in ventas if v["metodo_pago"] != METODO_APARTADO]
        costo = venta_sin_costo = 0.0
        sin_costo = 0
        for v in ventas:
            sub = sum(i["subtotal"] for i in v["items"]) or 1
            for i in v["items"]:
                pid = i.get("descontado_id") or (i["producto_id"] if i["origen"] == "principal" else enlace.get(i["producto_id"]))
                c = costos_p.get(pid) if pid else costos_r.get(i["producto_id"])
                neto = i["subtotal"] - v["descuento"] * i["subtotal"] / sub
                v.setdefault("_costo", 0.0); v.setdefault("_con_costo", 0.0)
                if not c:
                    sin_costo += i["cantidad"]; venta_sin_costo += neto
                else:
                    costo += c * i["cantidad"]
                    v["_costo"] += c * i["cantidad"]; v["_con_costo"] += neto
        return {"ventas": ventas, "costo": round(costo, 2), "sin_costo": sin_costo, "venta_sin_costo": round(venta_sin_costo, 2)}

    def _rapido_dia(self, desde, hasta):
        """Lo vendido en Rápido (sin pasar) entre dos fechas, con la ganancia que se conoce."""
        with conectar_rapido() as rc, conectar() as con:
            ventas = self._r_ventas(rc, "anulada = 0 AND principal_id IS NULL AND fecha >= ? AND fecha < ?", (desde, hasta), 100000)
            costos_r = {r["id"]: r["costo"] for r in rc.execute("SELECT id, costo, principal_id FROM productos")}
            enlace = {r["id"]: r["principal_id"] for r in rc.execute("SELECT id, principal_id FROM productos")}
            costos_p = {r["id"]: r["costo"] for r in con.execute("SELECT id, costo FROM productos")}
        total = ganancia = 0.0
        unidades = sin_costo = 0
        for v in ventas:
            if v["metodo_pago"] == METODO_APARTADO:
                continue
            total += v["total"]
            sub = sum(i["subtotal"] for i in v["items"]) or 1
            for i in v["items"]:
                unidades += i["cantidad"]
                pid = i.get("descontado_id") or (i["producto_id"] if i["origen"] == "principal" else enlace.get(i["producto_id"]))
                costo = costos_p.get(pid) if pid else costos_r.get(i["producto_id"])
                if costo is None:
                    sin_costo += i["cantidad"]
                    continue
                neto = i["subtotal"] - v["descuento"] * i["subtotal"] / sub
                ganancia += neto - costo * i["cantidad"]
        return {"total": round(total, 2), "ventas": len(ventas), "unidades": unidades, "ganancia": round(ganancia, 2), "sin_costo": sin_costo}

    # ================================================================ GASTOS DEL DÍA
    def crear_gasto(self, concepto: str, monto, metodo: str = "Efectivo", fecha: str = ""):
        concepto = " ".join(str(concepto or "").split())
        if not concepto:
            return {"ok": False, "error": "Escribe en qué se gastó"}
        try:
            monto = round(float(monto), 2)
        except (TypeError, ValueError):
            return {"ok": False, "error": "El monto no es un número válido"}
        if monto <= 0:
            return {"ok": False, "error": "El monto debe ser mayor que 0"}
        if monto > 50_000_000:
            return {"ok": False, "error": "Ese monto es demasiado grande: revisa los ceros"}
        try:
            cuando = fecha_registro(fecha)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        metodo = " ".join(str(metodo or "Efectivo").split()) or "Efectivo"
        with conectar() as con:
            gid = con.execute("INSERT INTO gastos (fecha, concepto, monto, metodo) VALUES (?,?,?,?)",
                              (cuando, concepto, monto, metodo)).lastrowid
        self.cambios_ventas += 1
        return {"ok": True, "id": gid}

    def borrar_gasto(self, gid: int):
        with conectar() as con:
            n = con.execute("UPDATE gastos SET anulado=1 WHERE id=? AND anulado=0", (int(gid),)).rowcount
            g = con.execute("SELECT concepto, monto, fecha FROM gastos WHERE id=?", (int(gid),)).fetchone()
            if n and g:
                self._log("gasto", f"Se borró el gasto «{g['concepto']}» de {dinero_txt(g['monto'])} (del {g['fecha'][:10]})", "", con)
        if not n:
            return {"ok": False, "error": "Ese gasto ya no existe"}
        self.cambios_ventas += 1
        return {"ok": True}

    def gastos_entre(self, desde: str, hasta: str):
        with conectar() as con:
            return filas(con.execute("SELECT * FROM gastos WHERE anulado=0 AND fecha >= ? AND fecha < ? ORDER BY fecha DESC, id DESC",
                                     (desde, hasta)))

    def gastos_dia(self, dia: str = ""):
        d = (dia or dt.date.today().isoformat())[:10]
        h = (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()
        lista = self.gastos_entre(d, h)
        return {"fecha": d, "gastos": lista, "total": round(sum(g["monto"] for g in lista), 2),
                "efectivo": round(sum(g["monto"] for g in lista if g["metodo"] == "Efectivo"), 2)}

    # ================================================================ DEUDAS Y GASTOS FIJOS
    # Los cálculos (próximo pago, estado, plan por día) están en ui/deudas-datos.js; aquí se guarda y se valida.
    @staticmethod
    def _deudas(con, donde: str = "borrado = 0", args=()):
        ds = filas(con.execute(f"SELECT * FROM deudas WHERE {donde} ORDER BY id", args))
        if not ds:
            return []
        ids = [d["id"] for d in ds]
        marcas = ",".join("?" * len(ids))
        pagos, fotos = {}, {}
        for x in filas(con.execute(f"SELECT * FROM deuda_pagos WHERE anulado = 0 AND deuda_id IN ({marcas}) ORDER BY fecha, id", ids)):
            pagos.setdefault(x["deuda_id"], []).append(x)
        for x in filas(con.execute(f"SELECT * FROM deuda_fotos WHERE deuda_id IN ({marcas}) ORDER BY id", ids)):
            fotos.setdefault(x["deuda_id"], []).append(x)
        for d in ds:
            d["activa"] = bool(d["activa"])
            d["pagos"] = pagos.get(d["id"], [])
            d["fotos"] = fotos.get(d["id"], [])
        return ds

    def deudas_lista(self):
        """Las deudas con sus pagos y fotos, y lo que entró y salió este mes (para «Lo que tienes que generar»)."""
        hoy = dt.date.today()
        ini = hoy.replace(day=1)
        fin = (ini + dt.timedelta(days=32)).replace(day=1)
        pv = self.proveedores_resumen("mes", hoy.isoformat())
        gastos = round(sum(g["monto"] for g in self.gastos_entre(ini.isoformat(), fin.isoformat())), 2)
        with conectar() as con:
            deudas = self._deudas(con)
        return {"deudas": deudas, "categorias": CATEGORIAS_DEUDA,
                "mes": {"desde": ini.isoformat(), "hasta": fin.isoformat(), "etiqueta": pv["etiqueta"],
                        "vendido": pv["vendido"], "mercancia": round(pv["contado"] + pv["pagado_periodo"], 2), "gastos": gastos}}

    def guardar_deuda(self, d: dict):
        try:
            v = validar_deuda(d)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        with conectar() as con:
            if d.get("id"):
                a = con.execute("SELECT * FROM deudas WHERE id=? AND borrado=0", (int(d["id"]),)).fetchone()
                if not a:
                    return {"ok": False, "error": "Esa deuda ya no existe"}
                pagado = con.execute("SELECT COALESCE(MAX(t),0) FROM (SELECT SUM(monto) t FROM deuda_pagos WHERE deuda_id=? AND anulado=0 GROUP BY periodo)",
                                     (a["id"],)).fetchone()[0]
                if v["monto"] < pagado - 0.005:
                    return {"ok": False, "error": f"Ya se abonaron {dinero_txt(pagado)} a un pago: el valor no puede ser menor"}
                if a["frecuencia"] != v["frecuencia"] and con.execute("SELECT 1 FROM deuda_pagos WHERE deuda_id=? AND anulado=0", (a["id"],)).fetchone():
                    return {"ok": False, "error": "Ya tiene pagos: no se puede cambiar entre «cada mes» y «un solo pago». Anota una deuda nueva."}
                con.execute("""UPDATE deudas SET nombre=?, categoria=?, monto=?, frecuencia=?, dia_pago=?, vence=?, aviso_dias=?,
                               acreedor=?, notas=?, activa=?, actualizado=? WHERE id=?""",
                            (v["nombre"], v["categoria"], v["monto"], v["frecuencia"], v["dia_pago"], v["vence"], v["aviso_dias"],
                             v["acreedor"], v["notas"], v["activa"], ahora(), a["id"]))
                did = a["id"]
            else:
                did = con.execute("""INSERT INTO deudas (nombre, categoria, monto, frecuencia, dia_pago, vence, aviso_dias, desde,
                                     acreedor, notas, activa, creado, actualizado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                  (v["nombre"], v["categoria"], v["monto"], v["frecuencia"], v["dia_pago"], v["vence"], v["aviso_dias"],
                                   v["desde"], v["acreedor"], v["notas"], v["activa"], ahora(), ahora())).lastrowid
        return {"ok": True, "id": did}

    def borrar_deuda(self, did: int):
        """No se borra de verdad: queda marcada (y sus pagos siguen en la base)."""
        with conectar() as con:
            a = con.execute("SELECT nombre, monto FROM deudas WHERE id=? AND borrado=0", (int(did),)).fetchone()
            if not a:
                return {"ok": False, "error": "Esa deuda ya no existe"}
            con.execute("UPDATE deudas SET borrado=1, actualizado=? WHERE id=?", (ahora(), int(did)))
            self._log("deuda", f"Se eliminó la deuda «{a['nombre']}» de {dinero_txt(a['monto'])}", "", con)
        return {"ok": True}

    @una_escritura_a_la_vez
    def pagar_deuda(self, did: int, monto, periodo: str, metodo: str = "Efectivo", foto: str = ""):
        """Registra un pago o un abono (si es menos de lo que falta) a un periodo de la deuda, con su comprobante."""
        metodo = " ".join(str(metodo or "Efectivo").split())[:40] or "Efectivo"
        try:
            datos = foto_jpeg(foto) if foto else None
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        with conectar() as con:
            d = con.execute("SELECT * FROM deudas WHERE id=? AND borrado=0", (int(did),)).fetchone()
            if not d:
                return {"ok": False, "error": "Esa deuda ya no existe"}
            pagos = filas(con.execute("SELECT periodo, monto FROM deuda_pagos WHERE deuda_id=? AND anulado=0", (d["id"],)))
            try:
                monto = validar_pago_deuda(dict(d), pagos, periodo, monto)
            except ValueError as e:
                return {"ok": False, "error": str(e)}
            nombre = None
            if datos:
                FOTOS_DIR.mkdir(parents=True, exist_ok=True)
                nombre = f"deuda{d['id']}_pago_{uuid.uuid4().hex[:8]}.jpg"
                (FOTOS_DIR / nombre).write_bytes(datos)
            try:
                pid = con.execute("INSERT INTO deuda_pagos (deuda_id, periodo, monto, metodo, fecha, foto, dispositivo_id) VALUES (?,?,?,?,?,?,?)",
                                  (d["id"], periodo, monto, metodo, ahora(), nombre, _did())).lastrowid
            except Exception:
                if nombre:
                    (FOTOS_DIR / nombre).unlink(missing_ok=True)
                raise
        falta = round(d["monto"] - sum(x["monto"] for x in pagos if x["periodo"] == periodo) - monto, 2)
        return {"ok": True, "id": pid, "monto": monto, "falta": max(falta, 0), "abono": falta > 0.005}

    def anular_pago_deuda(self, pid: int):
        with conectar() as con:
            x = con.execute("""SELECT p.monto, p.periodo, d.nombre FROM deuda_pagos p JOIN deudas d ON d.id = p.deuda_id
                               WHERE p.id=? AND p.anulado=0""", (int(pid),)).fetchone()
            if not x:
                return {"ok": False, "error": "Ese pago ya no existe"}
            con.execute("UPDATE deuda_pagos SET anulado=1 WHERE id=?", (int(pid),))
            self._log("deuda", f"Se quitó un pago de {dinero_txt(x['monto'])} de «{x['nombre']}» ({x['periodo']})", "", con)
        return {"ok": True}

    def guardar_foto_deuda(self, did: int, b64: str):
        try:
            datos = foto_jpeg(b64)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        if not datos:
            return {"ok": False, "error": "No llegó ninguna foto"}
        with conectar() as con:
            if not con.execute("SELECT 1 FROM deudas WHERE id=? AND borrado=0", (int(did),)).fetchone():
                return {"ok": False, "error": "Esa deuda ya no existe"}
            FOTOS_DIR.mkdir(parents=True, exist_ok=True)
            nombre = f"deuda{int(did)}_{uuid.uuid4().hex[:8]}.jpg"
            (FOTOS_DIR / nombre).write_bytes(datos)
            fid = con.execute("INSERT INTO deuda_fotos (deuda_id, archivo, creado) VALUES (?,?,?)", (int(did), nombre, ahora())).lastrowid
        return {"ok": True, "id": fid, "archivo": nombre}

    def borrar_foto_deuda(self, fid: int):
        with conectar() as con:
            f = con.execute("SELECT archivo FROM deuda_fotos WHERE id=?", (int(fid),)).fetchone()
            if not f:
                return {"ok": False, "error": "Esa foto ya no existe"}
            con.execute("DELETE FROM deuda_fotos WHERE id=?", (int(fid),))
        (FOTOS_DIR / f["archivo"]).unlink(missing_ok=True)
        return {"ok": True}

    def deudas_avisos_nuevos(self, claves: list):
        """De los recordatorios de hoy («deuda:id:periodo:día»), cuáles no se han mostrado. Los marca como vistos."""
        claves = [str(c)[:80] for c in (claves or [])][:200]
        with conectar() as con:
            nuevas = [c for c in claves if not con.execute("SELECT 1 FROM avisos_vistos WHERE clave=?", (c,)).fetchone()]
            con.executemany("INSERT OR IGNORE INTO avisos_vistos (clave, fecha) VALUES (?,?)", [(c, ahora()) for c in nuevas])
        return nuevas

    # ================================================================ ANOTACIONES (qué sirve y qué no a cada modelo)
    def listar_anotaciones(self, q: str = ""):
        with conectar() as con:
            lista = filas(con.execute("SELECT * FROM anotaciones WHERE activo=1 ORDER BY actualizado DESC, id DESC"))
        tokens = normalizar(q).split()
        if tokens:
            def ok(a):
                # «A16» o «vidrio A16»: el modelo o el producto (o la nota)
                modelos = [m.strip() for m in re.split(r"[,;/]| y ", a["modelos"]) if m.strip()]
                return (coincidencia(tokens, f"{a['producto']} {a['nota'] or ''}", modelos)
                        or coincidencia(tokens, a["nota"] or "", [a["producto"], *modelos]))
            lista = [a for a in lista if ok(a)]
        return lista

    def guardar_anotacion(self, a: dict):
        producto = " ".join(str(a.get("producto") or "").split())
        modelos = " ".join(str(a.get("modelos") or "").split())
        if not producto:
            return {"ok": False, "error": "Escribe el producto (ej.: vidrio A15)"}
        if not modelos:
            return {"ok": False, "error": "Escribe a qué marcas o modelos (ej.: A16, A17)"}
        sirve = 0 if str(a.get("sirve", 1)) in ("0", "false", "False", "no") else 1
        nota = " ".join(str(a.get("nota") or "").split())
        with conectar() as con:
            if a.get("id"):
                n = con.execute("UPDATE anotaciones SET producto=?, modelos=?, sirve=?, nota=?, actualizado=? WHERE id=? AND activo=1",
                                (producto, modelos, sirve, nota, ahora(), int(a["id"]))).rowcount
                if not n:
                    return {"ok": False, "error": "Esa anotación ya no existe"}
                return {"ok": True, "id": int(a["id"])}
            ya = con.execute("""SELECT id FROM anotaciones WHERE activo=1 AND lower(producto)=lower(?) AND lower(modelos)=lower(?) AND sirve=?""",
                             (producto, modelos, sirve)).fetchone()
            if ya:
                return {"ok": False, "error": "Esa anotación ya está guardada"}
            aid = con.execute("INSERT INTO anotaciones (producto, modelos, sirve, nota, creado, actualizado) VALUES (?,?,?,?,?,?)",
                              (producto, modelos, sirve, nota, ahora(), ahora())).lastrowid
        return {"ok": True, "id": aid}

    def borrar_anotacion(self, aid: int):
        with conectar() as con:
            con.execute("UPDATE anotaciones SET activo=0, actualizado=? WHERE id=?", (ahora(), int(aid)))
        return {"ok": True}

    # ================================================================ PROVEEDORES Y FACTURAS DE COMPRA
    @staticmethod
    def _fin_de_mes(d: dt.date) -> str:
        sig = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        return (sig - dt.timedelta(days=1)).isoformat()

    def _proveedor_id(self, con, nombre, contacto=""):
        nombre = " ".join(str(nombre or "").split())
        fila = next((r for r in con.execute("SELECT id, nombre, contacto FROM proveedores") if normalizar(r["nombre"]) == normalizar(nombre)), None)
        if fila:
            if contacto and contacto != (fila["contacto"] or ""):
                con.execute("UPDATE proveedores SET contacto=? WHERE id=?", (contacto, fila["id"]))
            return fila["id"]
        return con.execute("INSERT INTO proveedores (nombre, contacto, creado) VALUES (?,?,?)", (nombre, contacto, ahora())).lastrowid

    @staticmethod
    def _con_pagos(con, facturas):
        for f in facturas:
            pagos = filas(con.execute("SELECT * FROM pagos_factura WHERE factura_id=? ORDER BY fecha, id", (f["id"],)))
            f["pagos"] = pagos
            f["pagado"] = round(sum(x["monto"] for x in pagos), 2) if f["modalidad"] == "credito" else f["total"]
            f["debe"] = round(max(0.0, f["total"] - f["pagado"]), 2)
            f["saldada"] = f["debe"] <= 0.005
        return facturas

    def _facturas(self, con, where="1=1", args=()):
        fs = filas(con.execute(f"""SELECT f.*, p.nombre AS proveedor, p.contacto FROM facturas f JOIN proveedores p ON p.id = f.proveedor_id
                                   WHERE {where} ORDER BY f.fecha DESC, f.id DESC""", args))
        return self._con_pagos(con, fs)

    def lista_proveedores(self):
        """Proveedores de siempre (los que más se usan primero) con su contacto, forma de pago habitual y lo que se les debe."""
        with conectar() as con:
            provs = filas(con.execute("SELECT * FROM proveedores"))
            fs = self._facturas(con, "f.anulada = 0")
        por = {}
        for f in fs:
            por.setdefault(f["proveedor_id"], []).append(f)
        out = []
        for p in provs:
            lista = por.get(p["id"], [])
            out.append({**p, "compras": len(lista), "comprado": round(sum(f["total"] for f in lista), 2),
                        "debe": round(sum(f["debe"] for f in lista), 2),
                        "modalidad": lista[0]["modalidad"] if lista else "contado",
                        "ultima": lista[0]["fecha"] if lista else None})
        out.sort(key=lambda p: (-p["compras"], normalizar(p["nombre"])))
        return {"proveedores": out, "categorias": CATEGORIAS_COMPRA}

    def deuda_proveedor(self, nombre: str, excluir: int = 0):
        """Lo que se le debe a un proveedor y en qué fechas de pago (para juntar la nueva factura con esa deuda)."""
        with conectar() as con:
            fs = [f for f in self._facturas(con, "f.anulada = 0 AND f.modalidad = 'credito' AND f.id != ?", (int(excluir or 0),))
                  if not f["saldada"] and normalizar(f["proveedor"]) == normalizar(nombre or "")]
        if not fs:
            return None
        fechas = {}
        for f in fs:
            fechas[f["fecha_pago"]] = round(fechas.get(f["fecha_pago"], 0) + f["debe"], 2)
        return {"total": round(sum(f["debe"] for f in fs), 2), "n": len(fs),
                "fechas": [{"fecha_pago": k, "debe": v} for k, v in sorted(fechas.items())]}

    def guardar_factura(self, d: dict):
        """Registra (o corrige) una factura de compra a un proveedor. Contado = pagada ese día; crédito = se paga
        antes de `fecha_pago` (por defecto el último día del mes), sola o junto con lo que ya se le debe."""
        proveedor = " ".join(str(d.get("proveedor") or "").split())
        descripcion = " ".join(str(d.get("descripcion") or "").split())
        if not proveedor:
            return {"ok": False, "error": "Escribe a qué proveedor se le compró"}
        if not descripcion:
            return {"ok": False, "error": "Escribe qué se compró (ej.: 20 vidrios A15)"}
        try:
            total = round(float(d.get("total")), 2)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Escribe el total de la factura"}
        if total <= 0:
            return {"ok": False, "error": "El total debe ser mayor que 0"}
        if total > 500_000_000:
            return {"ok": False, "error": "Ese total es demasiado grande: revisa los ceros"}
        try:
            fecha = dt.date.fromisoformat(str(d.get("fecha") or dt.date.today().isoformat())[:10])
        except ValueError:
            return {"ok": False, "error": "La fecha de la compra no es válida"}
        if fecha > dt.date.today():
            return {"ok": False, "error": "La fecha de la compra no puede ser un día que todavía no llega"}
        modalidad = "credito" if d.get("modalidad") == "credito" else "contado"
        fecha_pago = None
        if modalidad == "credito":
            try:
                fecha_pago = dt.date.fromisoformat(str(d.get("fecha_pago"))[:10]).isoformat() if d.get("fecha_pago") else self._fin_de_mes(fecha)
            except ValueError:
                return {"ok": False, "error": "La fecha de pago no es válida"}
            if fecha_pago < fecha.isoformat():
                return {"ok": False, "error": "La fecha de pago no puede ser antes de la compra"}
        categoria = " ".join(str(d.get("categoria") or "").split())
        numero = " ".join(str(d.get("numero") or "").split())
        notas = " ".join(str(d.get("notas") or "").split())
        contacto = " ".join(str(d.get("contacto") or "").split())
        with conectar() as con:
            pid = self._proveedor_id(con, proveedor, contacto)
            if numero:
                rep = con.execute("SELECT id FROM facturas WHERE anulada=0 AND proveedor_id=? AND numero=? AND id != ?",
                                  (pid, numero, int(d.get("id") or 0))).fetchone()
                if rep:
                    return {"ok": False, "error": f"La factura {numero} de {proveedor} ya está registrada"}
            if not d.get("id") and not d.get("confirmar_repetida"):
                parecida = con.execute("""SELECT id FROM facturas WHERE anulada=0 AND proveedor_id=? AND fecha=? AND total=?""",
                                       (pid, fecha.isoformat(), total)).fetchone()
                if parecida:
                    return {"ok": False, "repetida": True,
                            "error": f"Ya hay una factura de {proveedor} del mismo día por el mismo total. ¿Es otra distinta?"}
            if d.get("id"):
                f = con.execute("SELECT * FROM facturas WHERE id=? AND anulada=0", (int(d["id"]),)).fetchone()
                if not f:
                    return {"ok": False, "error": "Esa factura ya no existe"}
                pagado = con.execute("SELECT COALESCE(SUM(monto),0) FROM pagos_factura WHERE factura_id=?", (f["id"],)).fetchone()[0]
                if modalidad == "credito" and total < pagado - 0.005:
                    return {"ok": False, "error": f"Ya se le abonaron {pagado:,.0f}: el total no puede ser menor".replace(",", ".")}
                con.execute("""UPDATE facturas SET proveedor_id=?, fecha=?, numero=?, descripcion=?, categoria=?, total=?, modalidad=?,
                               fecha_pago=?, notas=? WHERE id=?""",
                            (pid, fecha.isoformat(), numero, descripcion, categoria, total, modalidad, fecha_pago, notas, f["id"]))
                fid = f["id"]
            else:
                fid = con.execute("""INSERT INTO facturas (proveedor_id, fecha, numero, descripcion, categoria, total, modalidad, fecha_pago, notas, creado)
                                     VALUES (?,?,?,?,?,?,?,?,?,?)""",
                                  (pid, fecha.isoformat(), numero, descripcion, categoria, total, modalidad, fecha_pago, notas, ahora())).lastrowid
        return {"ok": True, "id": fid}

    def guardar_foto_factura(self, fid: int, b64: str):
        import base64
        try:
            datos = base64.b64decode(str(b64).split(",")[-1])
        except ValueError:
            return {"ok": False, "error": "La imagen no es válida"}
        if not datos.startswith(b"\xff\xd8"):
            return {"ok": False, "error": "La imagen debe ser JPEG"}
        with conectar() as con:
            f = con.execute("SELECT foto FROM facturas WHERE id=?", (int(fid),)).fetchone()
            if not f:
                return {"ok": False, "error": "Factura no encontrada"}
            nombre = f"factura{int(fid)}_{uuid.uuid4().hex[:8]}.jpg"
            (FOTOS_DIR / nombre).write_bytes(datos)
            con.execute("UPDATE facturas SET foto=? WHERE id=?", (nombre, int(fid)))
            if f["foto"]:
                (FOTOS_DIR / f["foto"]).unlink(missing_ok=True)
        return {"ok": True, "foto": nombre}

    def anular_factura(self, fid: int):
        with conectar() as con:
            n = con.execute("UPDATE facturas SET anulada=1 WHERE id=? AND anulada=0", (int(fid),)).rowcount
        return {"ok": True} if n else {"ok": False, "error": "Esa factura ya no existe"}

    @una_escritura_a_la_vez
    def pagar_facturas(self, ids: list, monto=None, metodo: str = "Efectivo", nota: str = ""):
        """Paga lo que se debe de una o varias facturas a crédito (todas juntas: «Pagué todo»).
        Con `monto` y una sola factura es un abono parcial."""
        ids = [int(x) for x in ids or []]
        if not ids:
            return {"ok": False, "error": "Elige qué factura pagar"}
        metodo = " ".join(str(metodo or "Efectivo").split()) or "Efectivo"
        with conectar() as con:
            fs = [f for f in self._facturas(con, f"f.id IN ({','.join('?' * len(ids))}) AND f.anulada = 0 AND f.modalidad = 'credito'", ids)
                  if not f["saldada"]]
            if not fs:
                return {"ok": False, "error": "Esas facturas ya están pagadas"}
            if monto not in (None, ""):
                if len(fs) != 1:
                    return {"ok": False, "error": "Un abono parcial es para una sola factura"}
                try:
                    monto = round(float(monto), 2)
                except (TypeError, ValueError):
                    return {"ok": False, "error": "El abono no es un número válido"}
                if monto <= 0:
                    return {"ok": False, "error": "El abono debe ser mayor que 0"}
                if monto > fs[0]["debe"] + 0.005:
                    return {"ok": False, "error": f"Solo se le deben {fs[0]['debe']:,.0f} de esta factura".replace(",", ".")}
                pagos = [(fs[0], monto)]
            else:
                pagos = [(f, f["debe"]) for f in fs]
            for f, m in pagos:
                con.execute("INSERT INTO pagos_factura (factura_id, fecha, monto, metodo, nota, dispositivo_id) VALUES (?,?,?,?,?,?)",
                            (f["id"], ahora(), m, metodo, " ".join(str(nota or "").split()), _did()))
        return {"ok": True, "pagado": round(sum(m for _, m in pagos), 2), "facturas": len(pagos)}

    def cambiar_fecha_pago(self, ids: list, fecha_pago: str):
        """Juntar o separar deudas: pone la misma fecha de pago a varias facturas."""
        try:
            fp = dt.date.fromisoformat(str(fecha_pago)[:10]).isoformat()
        except ValueError:
            return {"ok": False, "error": "La fecha no es válida"}
        ids = [int(x) for x in ids or []]
        with conectar() as con:
            con.executemany("UPDATE facturas SET fecha_pago=? WHERE id=? AND modalidad='credito' AND anulada=0", [(fp, i) for i in ids])
        return {"ok": True}

    def proveedores_resumen(self, periodo: str = "mes", ref: str | None = None, q: str = ""):
        """Deudas por pagar (juntas por proveedor y fecha), lo invertido en compras frente a lo vendido en el periodo,
        por proveedor y por categoría, y las facturas del periodo."""
        desde, hasta, etiqueta, _ = rango_periodo(periodo, ref)
        hoy = dt.date.today().isoformat()
        with conectar() as con:
            todas = self._facturas(con, "f.anulada = 0")
            vendido = con.execute("SELECT COALESCE(SUM(total),0), COALESCE(SUM(costo),0) FROM ventas WHERE anulada=0 AND fecha >= ? AND fecha < ?",
                                  (desde, hasta)).fetchone()
            pagado_periodo = con.execute("SELECT COALESCE(SUM(monto),0) FROM pagos_factura WHERE fecha >= ? AND fecha < ?",
                                         (desde, hasta)).fetchone()[0]
        rap = self._rapido_dia(desde, hasta)
        deudas = [f for f in todas if f["modalidad"] == "credito" and not f["saldada"]]
        grupos = {}
        for f in deudas:
            g = grupos.setdefault((f["proveedor_id"], f["fecha_pago"]), {"proveedor": f["proveedor"], "proveedor_id": f["proveedor_id"],
                                                                         "contacto": f["contacto"], "fecha_pago": f["fecha_pago"], "total": 0.0, "facturas": []})
            g["total"] = round(g["total"] + f["debe"], 2)
            g["facturas"].append(f)
        for g in grupos.values():
            g["dias"] = (dt.date.fromisoformat(g["fecha_pago"]) - dt.date.fromisoformat(hoy)).days
        del_periodo = [f for f in todas if desde[:10] <= f["fecha"] < hasta[:10]]
        tokens = normalizar(q).split()
        if tokens:
            del_periodo = [f for f in del_periodo if coincidencia(tokens, f"{f['proveedor']} {f['categoria']} {f['numero']} {f['notas']}",
                                                                 [f["descripcion"]])]
        invertido = round(sum(f["total"] for f in del_periodo), 2)
        vend = round(vendido[0] + rap["total"], 2)
        por_prov, por_cat = {}, {}
        for f in del_periodo:
            por_prov[f["proveedor"]] = round(por_prov.get(f["proveedor"], 0) + f["total"], 2)
            c = f["categoria"] or "Sin categoría"
            por_cat[c] = round(por_cat.get(c, 0) + f["total"], 2)
        return {
            "etiqueta": etiqueta, "desde": desde, "hasta": hasta,
            "deudas": sorted(grupos.values(), key=lambda g: (g["fecha_pago"], normalizar(g["proveedor"]))),
            "debe_total": round(sum(g["total"] for g in grupos.values()), 2),
            "invertido": invertido, "contado": round(sum(f["total"] for f in del_periodo if f["modalidad"] == "contado"), 2),
            "credito": round(sum(f["total"] for f in del_periodo if f["modalidad"] == "credito"), 2),
            "pagado_periodo": round(pagado_periodo, 2), "vendido": vend, "costo_vendido": round(vendido[1], 2),
            "ganancia_ventas": round(vendido[0] - vendido[1] + rap["ganancia"], 2),
            "diferencia": round(vend - invertido, 2),
            "por_proveedor": sorted(({"nombre": k, "total": v} for k, v in por_prov.items()), key=lambda x: -x["total"]),
            "por_categoria": sorted(({"nombre": k, "total": v} for k, v in por_cat.items()), key=lambda x: -x["total"]),
            "facturas": del_periodo,
        }

    def deudas_por_vencer(self, dias: int = 1):
        """Para el aviso de Inicio: deudas con proveedores que vencen hoy, mañana o ya vencieron."""
        r = self.proveedores_resumen("dia")
        return [g for g in r["deudas"] if g["dias"] <= dias]

    # ================================================================ APARTADOS (separados)
    # Se pueden hacer desde Ventas (productos del inventario: el stock queda reservado) o desde
    # Rápido (productos rápidos o del inventario: allí no se toca el stock, como todo en Rápido).
    @staticmethod
    def _base(origen):
        return conectar_rapido if origen == "rapido" else conectar

    def _lineas_apartado(self, origen, items):
        """Valida los productos → (lineas, subtotal) o (None, error). Cada línea: (origen, id, nombre, cant, lista, precio)."""
        lineas, subtotal, pedidos = [], 0.0, {}
        with conectar_rapido() as rc, conectar() as con:
            for it in items or []:
                o = "rapido" if origen == "rapido" and it.get("origen") == "rapido" else "principal"
                try:
                    pid = int(it.get("id"))
                    cant = int(it.get("cantidad") or 1)
                except (TypeError, ValueError):
                    return None, "Hay un producto inválido"
                if o == "rapido":
                    prod = rc.execute("SELECT id, nombre, precio FROM productos WHERE id=? AND activo=1", (pid,)).fetchone()
                    nombre, stock = (prod["nombre"] if prod else ""), None
                else:
                    ps = self._productos_con_refs(con, "p.id = ? AND p.activo = 1", (pid,))
                    prod = ps[0] if ps else None
                    nombre, stock = (prod["nombre_completo"] if prod else ""), (prod["stock"] if prod else 0)
                if not prod:
                    return None, "Hay un producto que ya no existe"
                try:
                    precio = round(float(it.get("precio", prod["precio"])), 2)
                except (TypeError, ValueError):
                    return None, f"Precio inválido en «{nombre}»"
                if precio <= 0 or cant <= 0:
                    return None, f"Revisa el precio y la cantidad de «{nombre}»"
                if origen == "principal":   # desde Ventas el producto se reserva: tiene que haber
                    pedidos[pid] = pedidos.get(pid, 0) + cant
                    if stock < pedidos[pid]:
                        return None, f"Stock insuficiente de «{nombre}» (quedan {stock})"
                lineas.append((o, pid, nombre, cant, prod["precio"], precio))
                subtotal += precio * cant
        if not lineas:
            return None, "Agrega al menos un producto"
        return (lineas, round(subtotal, 2)), None

    def crear_apartado(self, origen: str, items: list, abono=0, metodo: str = "", cliente: str = "",
                       telefono: str = "", nota: str = "", descuento=0, fecha: str = ""):
        """El cliente abona una parte y el producto queda guardado en la tienda hasta que pague el resto."""
        origen = "rapido" if origen == "rapido" else "principal"
        cliente = " ".join(str(cliente or "").split())
        metodo = " ".join(str(metodo or "").split())
        if not cliente:
            return {"ok": False, "error": "Escribe el nombre del cliente"}
        if not metodo:
            return {"ok": False, "error": "Elige cómo pagó el abono"}
        try:
            cuando = fecha_registro(fecha)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        try:
            abono = round(float(abono or 0), 2)
            descuento = round(float(descuento or 0), 2)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Revisa el abono y el descuento"}
        res, error = self._lineas_apartado(origen, items)
        if error:
            return {"ok": False, "error": error}
        lineas, subtotal = res
        if descuento < 0 or descuento >= subtotal:
            return {"ok": False, "error": "El descuento debe ser menor que el total"}
        total = round(subtotal - descuento, 2)
        if abono <= 0:
            return {"ok": False, "error": "Escribe cuánto abonó el cliente"}
        if abono >= total:
            return {"ok": False, "error": "Si paga todo de una vez no es apartado: regístralo como venta"}
        with self._base(origen)() as db:
            aid = db.execute("""INSERT INTO apartados (fecha, cliente, telefono, nota, subtotal, descuento, total)
                                VALUES (?,?,?,?,?,?,?)""",
                             (cuando, cliente, " ".join(str(telefono or "").split()), (nota or "").strip(), subtotal, descuento, total)).lastrowid
            for o, pid, nombre, cant, lista, precio in lineas:
                db.execute("""INSERT INTO apartado_items (apartado_id, origen, producto_id, nombre, cantidad, precio_lista, precio_unit, subtotal)
                              VALUES (?,?,?,?,?,?,?,?)""", (aid, o, pid, nombre, cant, lista, precio, round(precio * cant, 2)))
                if origen == "principal":   # reservado: ya no está disponible para otro cliente
                    db.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?", (cant, ahora(), pid))
            db.execute("INSERT INTO abonos (apartado_id, fecha, monto, metodo) VALUES (?,?,?,?)", (aid, cuando, abono, metodo))
        self.cambios_ventas += 1
        return {"ok": True, "id": aid, "origen": origen, "total": total, "abonado": abono, "saldo": round(total - abono, 2)}

    def _apartado(self, db, aid):
        a = db.execute("SELECT * FROM apartados WHERE id=?", (int(aid),)).fetchone()
        if not a:
            return None
        a = dict(a)
        a["items"] = filas(db.execute("SELECT * FROM apartado_items WHERE apartado_id=? ORDER BY id", (a["id"],)))
        a["abonos"] = filas(db.execute("SELECT * FROM abonos WHERE apartado_id=? ORDER BY fecha, id", (a["id"],)))
        a["abonado"] = round(sum(x["monto"] for x in a["abonos"]), 2)
        a["saldo"] = round(a["total"] - a["abonado"], 2)
        return a

    def abonar_apartado(self, origen: str, aid: int, monto=0, metodo: str = ""):
        origen = "rapido" if origen == "rapido" else "principal"
        metodo = " ".join(str(metodo or "").split())
        try:
            monto = round(float(monto or 0), 2)
        except (TypeError, ValueError):
            return {"ok": False, "error": "El abono no es un número válido"}
        if not metodo:
            return {"ok": False, "error": "Elige cómo pagó"}
        with self._base(origen)() as db:
            a = self._apartado(db, aid)
            if not a or a["estado"] != "pendiente":
                return {"ok": False, "error": "Ese apartado ya no está pendiente"}
            if monto <= 0 or monto > a["saldo"]:
                return {"ok": False, "error": f"El abono debe ser mayor que 0 y hasta {a['saldo']:,.0f} (lo que falta)"}
            db.execute("INSERT INTO abonos (apartado_id, fecha, monto, metodo) VALUES (?,?,?,?)", (a["id"], ahora(), monto, metodo))
        self.cambios_ventas += 1
        return {"ok": True, "saldo": round(a["saldo"] - monto, 2)}

    def entregar_apartado(self, origen: str, aid: int, metodo: str = ""):
        """El cliente paga lo que falta (con `metodo`) y se lleva el producto: el apartado pasa a ser una venta."""
        origen = "rapido" if origen == "rapido" else "principal"
        metodo = " ".join(str(metodo or "").split())
        with self._base(origen)() as db:
            a = self._apartado(db, aid)
            if not a or a["estado"] != "pendiente":
                return {"ok": False, "error": "Ese apartado ya no está pendiente"}
            if a["saldo"] > 0 and not metodo:
                return {"ok": False, "error": "Elige cómo pagó lo que faltaba"}
            if a["saldo"] > 0:
                db.execute("INSERT INTO abonos (apartado_id, fecha, monto, metodo) VALUES (?,?,?,?)", (a["id"], ahora(), a["saldo"], metodo))
            nota = f"Apartado #{a['id']} · {a['cliente']}" + (f" · {a['nota']}" if a["nota"] else "")
            if origen == "principal":
                costos = {r["id"]: r["costo"] for r in db.execute(
                    f"SELECT id, costo FROM productos WHERE id IN ({','.join('?' * len(a['items']))})", [i["producto_id"] for i in a["items"]])}
                costo = sum(costos.get(i["producto_id"], 0) * i["cantidad"] for i in a["items"])
                vid = db.execute("""INSERT INTO ventas (fecha, total, costo, nota, metodo_pago, descuento) VALUES (?,?,?,?,?,?)""",
                                 (ahora(), a["total"], round(costo, 2), nota, METODO_APARTADO, a["descuento"])).lastrowid
                for i in a["items"]:   # el stock ya se descontó al apartarlo
                    db.execute("""INSERT INTO venta_items (venta_id, producto_id, nombre, cantidad, precio_unit, costo_unit, subtotal)
                                  VALUES (?,?,?,?,?,?,?)""", (vid, i["producto_id"], i["nombre"], i["cantidad"], i["precio_unit"],
                                                              costos.get(i["producto_id"], 0), i["subtotal"]))
            else:
                vid = db.execute("""INSERT INTO ventas (fecha, subtotal, descuento, total, metodo_pago, nota) VALUES (?,?,?,?,?,?)""",
                                 (ahora(), a["subtotal"], a["descuento"], a["total"], METODO_APARTADO, nota)).lastrowid
                for i in a["items"]:
                    db.execute("""INSERT INTO venta_items (venta_id, origen, producto_id, nombre, cantidad, precio_lista, precio_unit, subtotal)
                                  VALUES (?,?,?,?,?,?,?,?)""", (vid, i["origen"], i["producto_id"], i["nombre"], i["cantidad"],
                                                                i["precio_lista"], i["precio_unit"], i["subtotal"]))
            db.execute("UPDATE apartados SET estado='entregado', cerrado_en=?, venta_id=? WHERE id=?", (ahora(), vid, a["id"]))
        self.cambios_ventas += 1
        return {"ok": True, "venta_id": vid, "total": a["total"]}

    def cancelar_apartado(self, origen: str, aid: int):
        """El cliente ya no lo quiere: el producto vuelve a estar disponible. Los abonos quedan anotados."""
        origen = "rapido" if origen == "rapido" else "principal"
        with self._base(origen)() as db:
            a = self._apartado(db, aid)
            if not a or a["estado"] != "pendiente":
                return {"ok": False, "error": "Ese apartado ya no está pendiente"}
            if origen == "principal":
                for i in a["items"]:
                    db.execute("UPDATE productos SET stock = stock + ?, actualizado=? WHERE id=?", (i["cantidad"], ahora(), i["producto_id"]))
            db.execute("UPDATE apartados SET estado='cancelado', cerrado_en=? WHERE id=?", (ahora(), a["id"]))
        self.cambios_ventas += 1
        return {"ok": True, "abonado": a["abonado"]}

    def listar_apartados(self, estado: str = "pendiente"):
        """Apartados de Ventas y de Rápido juntos, los más viejos primero (son los que más urgen)."""
        out = []
        for origen in ("principal", "rapido"):
            with self._base(origen)() as db:
                for (aid,) in db.execute("SELECT id FROM apartados WHERE estado=? ORDER BY fecha, id", (estado,)).fetchall():
                    a = self._apartado(db, aid)
                    a["origen"], a["clave"] = origen, f"{origen}-{aid}"
                    a["dias"] = (dt.date.today() - dt.date.fromisoformat(a["fecha"][:10])).days
                    out.append(a)
        out.sort(key=lambda a: a["fecha"])
        return out

    def _abonos_entre(self, desde, hasta):
        """Abonos de apartados (de las dos bases) recibidos entre dos fechas: es plata que entró ese día."""
        out = []
        for origen in ("principal", "rapido"):
            with self._base(origen)() as db:
                out += [{**r, "origen": origen} for r in filas(db.execute(
                    """SELECT b.*, a.cliente, a.total, a.estado FROM abonos b JOIN apartados a ON a.id = b.apartado_id
                       WHERE b.fecha >= ? AND b.fecha < ? ORDER BY b.fecha""", (desde, hasta)))]
        return out

    def pendientes_rapido(self):
        """Para las insignias de los botones «Extraer» del inventario y ventas."""
        with conectar_rapido() as rc:
            return {"productos": rc.execute("SELECT COUNT(*) FROM productos WHERE (activo = 1 OR id IN (SELECT i.producto_id FROM venta_items i JOIN ventas v ON v.id = i.venta_id WHERE i.origen = 'rapido' AND v.anulada = 0 AND v.principal_id IS NULL)) AND principal_id IS NULL").fetchone()[0],
                    "ventas": rc.execute("SELECT COUNT(*) FROM ventas WHERE anulada=0 AND principal_id IS NULL").fetchone()[0]}

    def tablero(self):
        hoy = dt.date.today().isoformat()
        res = {"dia": self.resumen("dia", hoy, con_rapido=False)["totales"]}   # Rápido va aparte (abajo)
        res["bajo_stock"] = sorted(
            [{"id": p["id"], "nombre": p["nombre_completo"], "stock": p["stock"], "stock_min": p["stock_min"]}
             for p in self.listar_productos() if p["stock"] <= p["stock_min"]], key=lambda p: p["stock"])
        with conectar() as con:
            inv = con.execute(
                """SELECT COALESCE(SUM(stock*costo),0) AS invertido, COALESCE(SUM(stock*precio),0) AS a_precio,
                          COALESCE(SUM(stock),0) AS unidades, COUNT(*) AS productos
                   FROM productos WHERE activo=1""").fetchone()
            res.update(dict(inv))
        res["recordatorios"] = self.listar_recordatorios()
        manana = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        res["rapido"] = self._rapido_dia(hoy, manana)
        res["gastos"] = self.gastos_dia(hoy)
        res["deudas"] = self.deudas_por_vencer()
        with conectar() as con:
            res["deudas_fijas"] = self._deudas(con)
        res["por_descontar"] = self.rapido_por_descontar()["unidades"]
        return res

    # ---------- recordatorios (productos que no hay y hay que conseguir)
    def listar_recordatorios(self, q: str = ""):
        with conectar() as con:
            return filas(con.execute(
                """SELECT * FROM recordatorios WHERE resuelto=0 ORDER BY id DESC""")) if not (q or "").strip() else [
                r for r in filas(con.execute("SELECT * FROM recordatorios WHERE resuelto=0 ORDER BY id DESC"))
                if coincidencia(normalizar(q).split(), r["nota"] or "", [r["texto"]])]

    def crear_recordatorio(self, texto: str, nota: str = ""):
        texto = (texto or "").strip()
        if not texto:
            return {"ok": False, "error": "Escribe qué producto hay que conseguir"}
        with conectar() as con:
            con.execute("INSERT INTO recordatorios (texto, nota, creado) VALUES (?,?,?)",
                        (texto, (nota or "").strip(), ahora()))
        return {"ok": True}

    def resolver_recordatorio(self, rid: int):
        with conectar() as con:
            con.execute("UPDATE recordatorios SET resuelto=1, resuelto_en=? WHERE id=?", (ahora(), int(rid)))
        return {"ok": True}

    def exportar_obsidian(self, periodo: str = "dia", ref: str | None = None):
        """Escribe el reporte como nota Markdown en la bóveda de Obsidian."""
        r = self.resumen(periodo, ref)
        t = r["totales"]
        VAULT_REPORTES.mkdir(parents=True, exist_ok=True)
        nombre = {"dia": "Diario", "semana": "Semanal", "mes": "Mensual", "trimestre": "Trimestral", "anio": "Anual"}[periodo]
        archivo = VAULT_REPORTES / f"{r['desde']} {nombre}.md"
        top = "\n".join(f"| {p['nombre']} | {p['unidades']} | {p['total']:,.2f} |" for p in r["top"]) or "| — | — | — |"
        metodos = "\n".join(f"| {m['metodo']} | {m['ventas']} | ${m['total']:,.2f} |" for m in r["por_metodo"]) or "| — | — | — |"
        archivo.write_text(f"""---
tipo: reporte-ventas
periodo: {periodo}
desde: {r['desde']}
hasta: {r['hasta']}
total: {t['total']}
ganancia: {t['ganancia']}
ventas: {t['ventas']}
unidades: {t['unidades']}
generado: {ahora()}
---
# Reporte {nombre.lower()} — {r['etiqueta']}

| Indicador | Valor |
|---|---|
| Total vendido | ${t['total']:,.2f} |
| Ganancia bruta | ${t['ganancia']:,.2f} |
| N.º de ventas | {t['ventas']} |
| Unidades | {t['unidades']} |
| Ticket promedio | ${t['ticket']:,.2f} |

## Productos más vendidos
| Producto | Unidades | Total |
|---|---|---|
{top}

## Por método de pago
| Método | Ventas | Total |
|---|---|---|
{metodos}

Volver a [[Inicio]]
""", encoding="utf-8")
        return {"ok": True, "ruta": str(archivo)}

    # ================================================================ CELULARES: emparejar, roles y lo que ve cada uno
    # El PC es la única base: el celular pide respuestas ya calculadas y escribe con estos mismos métodos.
    CODIGO_SEGUNDOS = 600          # el código de emparejar sirve 10 minutos y una sola vez
    PESTANAS = {"dueno": ["hoy", "vender", "registrar", "mes", "facturas", "deudas", "avisos"],
                "vendedora": ["hoy", "vender", "registrar", "avisos"]}

    def _negocio(self) -> dict:
        """El id fijo del negocio (se crea una vez) y su nombre, en config.json."""
        cfg = self._config()
        n = cfg.get("negocio") if isinstance(cfg.get("negocio"), dict) else {}
        if not n.get("id"):
            n = {"id": str(uuid.uuid4()), "nombre": n.get("nombre") or "SC Móvil Tec"}
            cfg["negocio"] = n
            cfg.setdefault("token", self.token)
            CONFIG_PATH.write_text(json.dumps(cfg), encoding="utf-8")
        return n

    def negocio(self):
        """Contrato común (docs/contrato-resumen.md): quién es este negocio."""
        n = self._negocio()
        return {"id": n["id"], "nombre": n["nombre"], "tipo": "tienda", "app": "scmoviltec", "version": VERSION}

    def guardar_nombre_negocio(self, nombre: str):
        nombre = " ".join(str(nombre or "").split())[:60]
        if not nombre:
            return {"ok": False, "error": "Escribe el nombre de la tienda"}
        n = self._negocio()
        cfg = self._config()
        cfg["negocio"] = {**n, "nombre": nombre}
        cfg.setdefault("token", self.token)
        CONFIG_PATH.write_text(json.dumps(cfg), encoding="utf-8")
        return {"ok": True}

    # ---------- conexión de lejos (Tailscale)
    def revisar_remoto(self):
        """Consulta Tailscale, pide su certificado y abre la dirección HTTPS para los celulares que están lejos."""
        info = tailscale.consultar(DATA_DIR / "certs")
        if info.get("cert") and self.puerto:
            try:
                self.puerto_https = servidor.iniciar_https(self, *info["cert"])
            except (OSError, ValueError) as e:
                info["error"] = f"No se pudo abrir la dirección segura: {e}"
        info.pop("cert", None)
        info["revisado"] = dt.datetime.now().timestamp()
        self.remoto = info
        return self.remoto_publico()

    def remoto_publico(self):
        r = self.remoto
        return {k: r.get(k) for k in ("instalado", "conectado", "estado", "nombre", "https_activo", "error")} | {
            "listo": bool(self.puerto_https and r.get("nombre")), "direccion": self.direcciones()["lejos"]}

    def direcciones(self):
        """Por dónde llega el celular: el Wi-Fi de la tienda y, si está listo, Tailscale."""
        local = f"http://{servidor.ip_local()}:{self.puerto}" if self.puerto else None
        lejos = f"https://{self.remoto['nombre']}:{self.puerto_https}" if self.puerto_https and self.remoto.get("nombre") else None
        return {"local": local, "lejos": lejos}

    def donde(self, ip: str) -> str:
        """'lejos' si llegó por Tailscale desde otra red; 'local' si está en el Wi-Fi de la tienda."""
        if not tailscale.es_tailscale(ip):
            return "local"
        if dt.datetime.now().timestamp() - (self.remoto.get("revisado") or 0) > 120:   # quién está directo cambia: se revisa cada 2 min
            est = tailscale.consultar(DATA_DIR / "certs", con_cert=False)
            self.remoto = {**self.remoto, "directos": est.get("directos", []), "revisado": dt.datetime.now().timestamp()}
        return "local" if ip in (self.remoto.get("directos") or []) else "lejos"

    # ---------- que el PC no se duerma
    def energia_estado(self):
        """Panel: si el PC está enchufado (y por eso no se duerme) y qué hace al cerrar la tapa."""
        c = energia.corriente()
        return {**c, "despierto": self._despierto.activo, "tapa": energia.tapa()}

    def energia_tapa_nada(self):
        """Botón del panel: enchufado, cerrar la tapa no hace nada (el PC sigue atendiendo a los celulares)."""
        r = energia.tapa_no_hace_nada()
        if r.get("ok"):
            self._log("ajuste", "Cerrar la tapa ya no duerme el PC (enchufado)", "")
        return r

    # ---------- emparejar y desconectar
    def celulares(self):
        """Panel del PC: los celulares conectados, cuándo se usó cada uno y si fue en la tienda o de lejos."""
        with conectar() as con:
            ds = filas(con.execute("""SELECT id, nombre, rol, creado, ultimo_uso, donde, activo, desconectado_en
                                      FROM dispositivos ORDER BY activo DESC, COALESCE(ultimo_uso, creado) DESC"""))
        for d in ds:
            d["activo"] = bool(d["activo"])
            d["rol_txt"] = ROLES.get(d["rol"], d["rol"])
        return {"celulares": ds, "remoto": self.remoto_publico(), "direcciones": self.direcciones(),
                "negocio": self.negocio(), "energia": self.energia_estado()}

    def celular_codigo(self, nombre: str, rol: str):
        """«Conectar un celular»: QR y código de 6 dígitos, de un solo uso, que vence en 10 minutos."""
        nombre = " ".join(str(nombre or "").split())[:40]
        if not nombre:
            return {"ok": False, "error": "Escribe el nombre de quien va a usar el celular"}
        if rol not in ROLES:
            return {"ok": False, "error": "Elige si es Dueño o Vendedora"}
        if not self.puerto:
            return {"ok": False, "error": "No se pudo abrir el servidor (puertos ocupados)"}
        ahora_s = dt.datetime.now().timestamp()
        self._codigos = {c: v for c, v in self._codigos.items() if v["vence"] > ahora_s}
        codigo = f"{secrets.randbelow(10 ** 6):06d}"
        while codigo in self._codigos:
            codigo = f"{secrets.randbelow(10 ** 6):06d}"
        self._codigos[codigo] = {"nombre": nombre, "rol": rol, "vence": ahora_s + self.CODIGO_SEGUNDOS}
        dirs = self.direcciones()
        qr = lambda u: segno.make(u, error="m").svg_inline(scale=5, border=2, dark="#000000", light="#ffffff", omitsize=True)
        out = {"ok": True, "codigo": codigo, "nombre": nombre, "rol": rol, "rol_txt": ROLES[rol], "segundos": self.CODIGO_SEGUNDOS,
               "url": f"{dirs['local']}/m#par={codigo}", "url_lejos": None, "qr_lejos": None}
        out["qr"] = qr(out["url"])
        if dirs["lejos"]:
            out["url_lejos"] = f"{dirs['lejos']}/m#par={codigo}"
            out["qr_lejos"] = qr(out["url_lejos"])
        return out

    def celular_codigo_usado(self, codigo: str):
        """El panel pregunta si ya se usó el código, para cerrar el QR y mostrar el celular nuevo."""
        did = self._emparejados.get(str(codigo))
        return {"usado": bool(did), "id": did}

    def celular_cancelar_codigo(self, codigo: str):
        self._codigos.pop(str(codigo), None)
        return {"ok": True}

    CODIGO_MALO = "Ese código no sirve o ya venció. Pide uno nuevo en el PC: Celulares → Conectar un celular."

    def _codigo_vigente(self, codigo: str, gastar: bool):
        codigo = re.sub(r"\D", "", str(codigo or ""))
        c = self._codigos.pop(codigo, None) if gastar else self._codigos.get(codigo)   # de un solo uso, sirva o no
        return codigo, (c if c and c["vence"] >= dt.datetime.now().timestamp() else None)

    def celulares_elegibles(self, codigo: str):
        """Con un código vigente (sin gastarlo): los celulares de ese rol que ya están conectados, para que un
        celular que perdió su llave vuelva a ser el mismo («Este celular ya estaba conectado») y no quede repetido."""
        _, c = self._codigo_vigente(codigo, gastar=False)
        if not c:
            return {"ok": False, "error": self.CODIGO_MALO}
        with conectar() as con:
            ds = filas(con.execute("""SELECT id, nombre, rol, ultimo_uso FROM dispositivos WHERE activo=1 AND rol=?
                                      ORDER BY COALESCE(ultimo_uso, creado) DESC""", (c["rol"],)))
        return {"ok": True, "nombre": c["nombre"], "rol": c["rol"], "rol_txt": ROLES[c["rol"]],
                "celulares": [{**d, "rol_txt": ROLES[d["rol"]]} for d in ds]}

    def emparejar(self, codigo: str, ip: str = "", anterior: str = "", dispositivo=None):
        """El celular manda el código: recibe su propio token (256 bits). El PC guarda solo su hash.
        - `anterior`: la llave que ya tenía este celular. Si sigue sirviendo, es el mismo celular: se le pone el
          nombre y el rol del código nuevo (lo decide el PC) y sigue con su llave. No queda repetido.
        - `dispositivo`: el que eligió en «Este celular ya estaba conectado» (mismo rol que el código): recibe una
          llave más y sigue siendo el mismo, con su historial."""
        codigo, c = self._codigo_vigente(codigo, gastar=True)
        if not c:
            return {"ok": False, "error": self.CODIGO_MALO}
        previo = self.celular_por_token(anterior, ip) if anterior else None
        if previo or dispositivo:
            with conectar() as con:
                if previo:
                    did, token = previo["id"], anterior
                    con.execute("UPDATE dispositivos SET nombre=?, rol=? WHERE id=?", (c["nombre"], c["rol"], did))
                    nombre, rol = c["nombre"], c["rol"]
                else:
                    try:
                        did = int(dispositivo)
                    except (TypeError, ValueError):
                        did = 0
                    d = con.execute("SELECT id, nombre, rol FROM dispositivos WHERE id=? AND activo=1", (did,)).fetchone()
                    if not d or d["rol"] != c["rol"]:
                        return {"ok": False, "error": "Ese celular ya no está conectado. Pide un código nuevo y conéctalo como nuevo."}
                    token, nombre, rol = secrets.token_urlsafe(32), d["nombre"], d["rol"]
                    con.execute("INSERT INTO celular_llaves (token_hash, dispositivo_id, creado) VALUES (?,?,?)",
                                (hash_token(token), did, ahora()))
                con.execute("UPDATE dispositivos SET ultimo_uso=?, ultima_ip=?, donde=? WHERE id=?", (ahora(), ip, self.donde(ip), did))
                self._log("celular", f"Volvió a conectarse el celular de {nombre} ({ROLES[rol]})", "", con)
            self._emparejados[codigo] = did
            self.cambios += 1
            return {"ok": True, "token": token, "reanudado": True,
                    "dispositivo": {"id": did, "nombre": nombre, "rol": rol, "rol_txt": ROLES[rol]}}
        token = secrets.token_urlsafe(32)
        with conectar() as con:
            did = con.execute("""INSERT INTO dispositivos (nombre, rol, token_hash, creado, ultimo_uso, ultima_ip, donde)
                                 VALUES (?,?,?,?,?,?,?)""",
                              (c["nombre"], c["rol"], hash_token(token), ahora(), ahora(), ip, self.donde(ip))).lastrowid
            self._log("celular", f"Se conectó el celular de {c['nombre']} ({ROLES[c['rol']]})", "", con)
        self._emparejados[codigo] = did
        self.cambios += 1
        return {"ok": True, "token": token, "dispositivo": {"id": did, "nombre": c["nombre"], "rol": c["rol"], "rol_txt": ROLES[c["rol"]]}}

    def celular_por_token(self, token: str, ip: str = ""):
        """El celular dueño de ese token, si sigue conectado (si lo desconectaron, pierde el acceso al instante)."""
        if not token:
            return None
        with conectar() as con:
            h = hash_token(token)
            d = con.execute("SELECT id, nombre, rol, ultimo_uso, ultima_ip FROM dispositivos WHERE token_hash=? AND activo=1",
                            (h,)).fetchone() or con.execute(
                """SELECT d.id, d.nombre, d.rol, d.ultimo_uso, d.ultima_ip FROM celular_llaves l
                   JOIN dispositivos d ON d.id = l.dispositivo_id WHERE l.token_hash=? AND d.activo=1""", (h,)).fetchone()
            if not d:
                return None
            d = dict(d)
            viejo = not d["ultimo_uso"] or (dt.datetime.now() - dt.datetime.fromisoformat(d["ultimo_uso"])).total_seconds() > 60
            if viejo or d["ultima_ip"] != ip:   # se anota a lo sumo una vez por minuto
                d["donde"] = self.donde(ip)
                con.execute("UPDATE dispositivos SET ultimo_uso=?, ultima_ip=?, donde=? WHERE id=?", (ahora(), ip, d["donde"], d["id"]))
        d.pop("ultima_ip", None)
        d.pop("ultimo_uso", None)
        return d

    def celular_desconectar(self, did: int):
        """Para un celular perdido o de alguien que ya no trabaja: deja de entrar al instante. No se borra su historial."""
        with conectar() as con:
            d = con.execute("SELECT nombre, rol FROM dispositivos WHERE id=? AND activo=1", (int(did),)).fetchone()
            if not d:
                return {"ok": False, "error": "Ese celular ya estaba desconectado"}
            con.execute("UPDATE dispositivos SET activo=0, desconectado_en=? WHERE id=?", (ahora(), int(did)))
            self._log("celular", f"Se desconectó el celular de {d['nombre']} ({ROLES.get(d['rol'], d['rol'])})", "", con)
        return {"ok": True}

    @staticmethod
    def _nombres_celulares() -> dict:
        with conectar() as con:
            return {r["id"]: r["nombre"] for r in con.execute("SELECT id, nombre FROM dispositivos")}

    @contextmanager
    def como_celular(self, d: dict):
        """Lo que se registre dentro queda a nombre de ese celular (ventas, productos, pagos, bitácora)."""
        _CELULAR.d = d
        try:
            yield
        finally:
            _CELULAR.d = None

    def peticion_previa(self, uid: str, did: int):
        """Si esa petición ya se atendió (reintento por mala señal), su misma respuesta."""
        with conectar() as con:
            r = con.execute("SELECT dispositivo_id, respuesta FROM peticiones WHERE uid=?", (str(uid),)).fetchone()
        if not r:
            return None
        if r["dispositivo_id"] != did:
            return {"ok": False, "error": "Petición repetida de otro celular"}
        return json.loads(r["respuesta"])

    def guardar_peticion(self, uid: str, did: int, ruta: str, respuesta: dict):
        with conectar() as con:
            con.execute("INSERT OR IGNORE INTO peticiones (uid, dispositivo_id, fecha, ruta, respuesta) VALUES (?,?,?,?,?)",
                        (str(uid), did, ahora(), ruta, json.dumps(respuesta, ensure_ascii=False)))
            con.execute("DELETE FROM peticiones WHERE fecha < ?", ((dt.datetime.now() - dt.timedelta(days=30)).isoformat(timespec="seconds"),))

    def anotar_celular(self, tipo: str, texto: str, origen: str = ""):
        """Bitácora de lo que hizo el celular: «Vendió Laura (celular) · 3:12 p. m.» se arma con esto."""
        self._log(tipo, texto, origen)

    # ---------- lo que ve el celular (respuestas cortas, ya calculadas; sin costos para la vendedora)
    def movil_yo(self, d: dict, ip: str = ""):
        return {"id": d["id"], "nombre": d["nombre"], "rol": d["rol"], "rol_txt": ROLES.get(d["rol"], d["rol"]),
                "donde": self.donde(ip), "negocio": self.negocio()["nombre"], "version": VERSION,
                "pestanas": self.PESTANAS.get(d["rol"], []), "direcciones": self.direcciones(), "metodos": self.metodos_pago(),
                "tema": self.preferencias().get("tema") or ""}

    def movil_hoy(self, rol: str):
        hoy = dt.date.today().isoformat()
        t = self.resumen("dia", hoy)
        g = self.gastos_dia(hoy)
        tot = t["totales"]
        with conectar() as con:   # lo anotado en Ventas por día: la caja contada y los sobrantes (suman a lo vendido)
            c = con.execute("SELECT caja, sobrante, sobrante_cuenta FROM dia_caja WHERE fecha=?", (hoy,)).fetchone()
        caja, s_ef, s_cu = (c["caja"], c["sobrante"] or 0, c["sobrante_cuenta"] or 0) if c else (None, 0, 0)
        metodos = [{"metodo": m["metodo"], "ventas": m["ventas"], "total": round(m["total"])} for m in t["por_metodo"]]
        if s_ef:
            ef = next((m for m in metodos if m["metodo"] == "Efectivo"), None)
            if not ef:
                metodos.insert(0, ef := {"metodo": "Efectivo", "ventas": 0, "total": 0})
            ef["total"] += round(s_ef); ef["sobrante"] = round(s_ef)
        efectivo = sum(m["total"] for m in t["por_metodo"] if m["metodo"] == "Efectivo") + s_ef
        vendido = tot["total"] + s_ef + s_cu
        transferencias = sum(m["total"] for m in t["por_metodo"] if m["metodo"] not in ("Efectivo", METODO_APARTADO)) + s_cu
        ultimas = [v for v in self.ventas_para_movil(25)["ventas"] if v["fecha"][:10] == hoy][:15]
        return {"fecha": hoy, "vendido": round(vendido), "ventas": tot["ventas"], "por_metodo": metodos,
                "sobrante_efectivo": round(s_ef), "sobrante_cuenta": round(s_cu), "sobrante": round(s_ef + s_cu),
                "caja": None if caja is None else round(caja), "transferencias": round(transferencias),
                "gastos": round(g["total"]), "gastos_lista": [{"concepto": x["concepto"], "monto": round(x["monto"]), "metodo": x["metodo"]} for x in g["gastos"]],
                "queda": round(vendido - g["total"]), "efectivo_caja": round(efectivo - g["efectivo"]),
                "ganancia": round(tot["ganancia"]) if rol == "dueno" else None,
                "ultimas": [{k: v[k] for k in ("origen", "clave", "id", "fecha", "total", "metodo", "anulada", "comprobante", "items", "quien")}
                            for v in ultimas]}

    def movil_productos(self, q: str, rol: str):
        """Para vender y para la foto: lo del inventario (con stock y foto) y los productos nuevos de Rápido."""
        r = self.rapido_productos(q or "")
        ids = [p["id"] for p in r["principal"]][:40]
        extra = {}
        if ids:
            with conectar() as con:
                extra = {x["id"]: x for x in filas(con.execute(
                    f"""SELECT p.id, p.foto, p.ubicacion, p.costo, t.nombre AS tipo, COALESCE(t.icono,'') AS icono
                        FROM productos p LEFT JOIN tipos t ON t.id = p.tipo_id WHERE p.id IN ({','.join('?' * len(ids))})""", ids))}
        dueno = rol == "dueno"
        principal = [{"origen": "principal", "id": p["id"], "nombre": p["nombre"], "precio": round(p["precio"] or 0), "stock": p["stock"],
                      "codigo": p["codigo"], "foto": extra.get(p["id"], {}).get("foto"),
                      "tipo": extra.get(p["id"], {}).get("tipo") or "", "icono": extra.get(p["id"], {}).get("icono") or "", "ubicacion": extra.get(p["id"], {}).get("ubicacion") or "",
                      **({"costo": round(extra.get(p["id"], {}).get("costo") or 0)} if dueno else {})} for p in r["principal"][:40]]
        rapidos = [{"origen": "rapido", "id": p["id"], "nombre": p["nombre"], "precio": round(p["precio"] or 0),
                    "stock": p["principal_stock"], "nuevo": not p["extraido"],
                    **({"costo": round(p["costo"]) if p.get("costo") is not None else None} if dueno else {})}
                   for p in r["rapidos"][:30]]
        todos = principal + rapidos
        todos.sort(key=lambda p: p["stock"] is not None and p["stock"] < 1)   # lo agotado al final
        return {"productos": todos}

    def movil_registrar_producto(self, p: dict, rol: str):
        """Registrar producto desde el celular: tipo, referencias, precio y (opcional) cuántos hay."""
        datos = {"tipo": p.get("tipo"), "refs": p.get("refs") or [], "precio": p.get("precio") or 0}
        if rol == "dueno" and p.get("costo") not in (None, ""):
            datos["costo"] = p.get("costo")
        try:
            cant = int(str(p.get("cantidad") or "0").strip() or 0)
            float(datos["precio"] or 0)
            float(datos.get("costo") or 0)
        except ValueError:
            return {"ok": False, "error": "Revisa el precio y la cantidad: solo números"}
        if cant < 0 or cant > 10000:
            return {"ok": False, "error": "Revisa la cantidad"}
        if cant:
            datos["stock"] = cant
        r = self.guardar_producto(datos)
        if r.get("ok"):
            with conectar() as con:
                nombre = self._productos_con_refs(con, "p.id = ?", (r["id"],))[0]["nombre_completo"]
            self._log("producto", f"Registró «{nombre}»" + (f" con {cant} unidades" if cant else " (sin stock)"), "inventario")
            self.cambios += 1
            r = {"ok": True, "id": r["id"], "nombre": nombre}
        return r

    def movil_mes(self):
        m = self.meta_mes()
        return {k: (round(m[k]) if isinstance(m[k], float) and k != "margen" and k != "avance" else m[k])
                for k in ("etiqueta", "meta", "vendido", "avance", "ganancia", "margen", "ventas", "ticket", "esperado", "proyeccion",
                          "falta", "dias_restantes", "por_dia_necesario", "promedio_dia", "meta_hoy", "estado")} | {
            "dias": [{"fecha": x["fecha"], "plan": round(x["plan"]), "vendido": round(x["vendido"])} for x in m["dias"]],
            "consejos": m["consejos"][:3]}

    def movil_facturas(self):
        r = self.proveedores_resumen("mes")
        hoy = dt.date.today()
        grupos = []
        for g in r["deudas"]:
            grupos.append({"proveedor": g["proveedor"], "contacto": g["contacto"], "fecha_pago": g["fecha_pago"], "dias": g["dias"],
                           "total": round(g["total"]), "facturas": [{"id": f["id"], "fecha": f["fecha"], "numero": f["numero"], "descripcion": f["descripcion"],
                                                                      "total": round(f["total"]), "debe": round(f["debe"]), "foto": f["foto"]} for f in g["facturas"]]})
        recientes = [{"id": f["id"], "proveedor": f["proveedor"], "fecha": f["fecha"], "descripcion": f["descripcion"], "total": round(f["total"]),
                      "debe": round(f["debe"]), "modalidad": f["modalidad"], "foto": f["foto"]} for f in r["facturas"][:15]]
        return {"etiqueta": r["etiqueta"], "debe_total": round(r["debe_total"]), "invertido": round(r["invertido"]),
                "vencido": round(sum(g["total"] for g in r["deudas"] if g["dias"] < 0)), "grupos": grupos, "recientes": recientes,
                "hoy": hoy.isoformat()}

    def movil_foto_factura(self, fid: int, datos: bytes):
        import base64
        r = self.guardar_foto_factura(fid, base64.b64encode(datos).decode())
        if r.get("ok"):
            self._log("factura", f"Subió la foto de la factura #{int(fid)}", "")
        return r

    def movil_pagar_factura(self, fid: int, monto=None, metodo: str = "Efectivo"):
        r = self.pagar_facturas([int(fid)], monto, metodo, "Desde el celular")
        if r.get("ok"):
            self._log("factura", f"Pagó {dinero_txt(r['pagado'])} de la factura #{int(fid)} ({metodo})", "")
        return r

    def movil_pagar_deuda(self, did: int, monto, periodo: str, metodo: str = "Efectivo", foto: str = ""):
        r = self.pagar_deuda(did, monto, periodo, metodo, foto)
        if r.get("ok"):
            with conectar() as con:
                n = con.execute("SELECT nombre FROM deudas WHERE id=?", (int(did),)).fetchone()
            self._log("deuda", f"{'Abonó' if r['abono'] else 'Pagó'} {dinero_txt(r['monto'])} de «{n['nombre'] if n else did}» ({periodo})", "")
        return r

    def movil_avisos(self, rol: str):
        """Lo mismo que el Inicio del PC. La vendedora solo ve los de stock y productos."""
        t = self.tablero()
        out = {"bajo_stock": t["bajo_stock"][:30], "conseguir": [{"id": r["id"], "texto": r["texto"], "nota": r["nota"]} for r in t["recordatorios"]],
               "por_descontar": t["por_descontar"], "nuevos": self.pendientes_rapido()["productos"]}
        if rol == "dueno":
            out["proveedores"] = [{"proveedor": g["proveedor"], "dias": g["dias"], "total": round(g["total"]), "fecha_pago": g["fecha_pago"]} for g in t["deudas"]]
            out["deudas_fijas"] = t["deudas_fijas"]
        return out

    def movil_vender(self, items: list, metodo: str = "", descuento=0, nota: str = ""):
        """Vender desde el celular: el stock se vuelve a revisar aquí, de a una venta a la vez."""
        lineas = [{"origen": "principal" if it.get("origen") == "principal" else "rapido", "id": int(it["id"]),
                   "cantidad": int(it.get("cantidad") or 1), **({"precio": it["precio"]} if it.get("precio") not in (None, "") else {})}
                  for it in (items or [])]
        r = self.rapido_registrar_venta(lineas, metodo, descuento, nota)
        if r.get("ok"):
            with conectar_rapido() as rc:
                det = ", ".join(f"{i['cantidad']}× {i['nombre']}" for i in rc.execute("SELECT nombre, cantidad FROM venta_items WHERE venta_id=?", (r["id"],)))
            self._log("venta", f"Vendió {dinero_txt(r['total'])} ({metodo}): {det}", "rapido")
        return r

    # ---------- contrato de resumen (igual para la tienda, el taller y los que vengan)
    def resumen_contrato(self, periodo: str = "dia", fecha: str = "", rol: str = "dueno"):
        if periodo not in ("dia", "mes"):
            return {"ok": False, "error": "periodo debe ser dia o mes"}
        try:
            ref = dt.date.fromisoformat(fecha).isoformat() if fecha else dt.date.today().isoformat()
        except ValueError:
            return {"ok": False, "error": "fecha debe ser AAAA-MM-DD"}
        desde, hasta, _, _ = rango_periodo(periodo, ref)
        t = self.resumen(periodo, ref)["totales"]
        por_metodo = {m["metodo"]: round(m["total"]) for m in self.resumen(periodo, ref)["por_metodo"]}
        gastos = sum(g["monto"] for g in self.gastos_entre(desde, hasta))
        compras = self.proveedores_resumen(periodo, ref)["invertido"]
        m = self.meta_mes(ref)
        if periodo == "mes":
            meta, avance = m["meta"], m["avance"]
        else:
            dia = next((x for x in m["dias"] if x["fecha"] == ref), None)
            meta = dia["plan"] if dia else 0
            avance = round(t["total"] / meta * 100, 1) if meta else 0
        dueno = rol == "dueno"
        return {"negocio_id": self.negocio()["id"], "periodo": periodo, "desde": desde, "hasta": hasta, "moneda": "COP",
                "vendido": round(t["total"]), "ventas": t["ventas"], "por_metodo": por_metodo,
                "gastos": round(gastos), "compras": round(compras) if dueno else None, "ganancia": round(t["ganancia"]) if dueno else None,
                "meta": {"monto": round(meta), "avance": round(avance)},
                "pendientes": self._pendientes_contrato(), "por_persona": self._por_persona(desde, hasta)}

    def _pendientes_contrato(self):
        hoy = dt.date.today()
        vencidas = pronto = 0.0
        with conectar() as con:
            for d in self._deudas(con, "borrado = 0 AND activa = 1"):
                p = proximo_pago_deuda(d, hoy)
                if not p or not p["vence"]:
                    continue
                if p["vence"] < hoy:
                    vencidas += p["falta"]
                elif (p["vence"] - hoy).days <= 7:
                    pronto += p["falta"]
        return {"deudas_vencidas": round(vencidas), "por_vencer_7d": round(pronto),
                "facturas_por_pagar": round(self.proveedores_resumen("dia")["debe_total"])}

    def _por_persona(self, desde, hasta):
        """Lo vendido por cada quien (celulares por su nombre; lo del PC como «PC»)."""
        nombres = self._nombres_celulares()
        tot = {}
        with conectar() as con:
            filas_p = con.execute("SELECT dispositivo_id, COUNT(*), COALESCE(SUM(total),0) FROM ventas WHERE anulada=0 AND fecha >= ? AND fecha < ? GROUP BY dispositivo_id",
                                  (desde, hasta)).fetchall()
        with conectar_rapido() as rc:
            filas_r = rc.execute("""SELECT dispositivo_id, COUNT(*), COALESCE(SUM(total),0) FROM ventas
                                    WHERE anulada=0 AND principal_id IS NULL AND fecha >= ? AND fecha < ? GROUP BY dispositivo_id""",
                                 (desde, hasta)).fetchall()
        for did, n, total in list(filas_p) + list(filas_r):
            k = nombres.get(did, "PC") if did else "PC"
            x = tot.setdefault(k, {"nombre": k, "vendido": 0, "ventas": 0})
            x["vendido"] += total
            x["ventas"] += n
        return sorted(({**x, "vendido": round(x["vendido"])} for x in tot.values()), key=lambda x: -x["vendido"])

    def carpeta_datos(self):
        return str(DATA_DIR)


def main():
    if getattr(sys, "frozen", False):
        # restos de una actualización que no terminó (si el script ya no está corriendo)
        exe = Path(sys.executable).resolve()
        if not exe.with_name("actualizar.bat").exists():
            exe.with_name("Inventario_nuevo.exe").unlink(missing_ok=True)
    # una sola app por PC: si ya hay una abierta, se trae al frente y esta se cierra
    candado = instancia.asegurar_unica(APP_NAME, servidor.PUERTO)
    if candado is None:
        return
    api = Api()
    api.iniciar_servidor(esperar_puerto=20)
    api._despierto.iniciar()   # enchufado: el PC no se duerme mientras la app atiende a los celulares
    webview.create_window(APP_NAME, url=recurso("ui/index.html"), js_api=api,
                          width=1200, height=800, min_size=(900, 600))
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
