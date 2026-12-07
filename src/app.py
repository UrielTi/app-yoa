"""Inventario — app local de inventario y ventas.

Backend en Python + SQLite. La interfaz es HTML/CSS/JS servida dentro de una
ventana nativa (pywebview usa el WebView2 de Edge que ya trae Windows 11).
"""
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import urllib.request
import uuid
import datetime as dt
from pathlib import Path

import segno
import webview

import servidor

APP_NAME = "Inventario"
VERSION = "1.0.0"
# "usuario/repositorio" público en GitHub donde se publican los Releases con el .exe.
# Vacío = el actualizador queda apagado.
GITHUB_REPO = "UrielTi/app-yoa"


# ---------------------------------------------------------------- rutas
def base_dir() -> Path:
    """Carpeta donde viven los datos: junto al .exe (o junto al proyecto en desarrollo)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def recurso(rel: str) -> str:
    """Ruta a archivos empaquetados (la carpeta ui)."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return str(root / rel)


DATA_DIR = Path(os.environ.get("INVENTARIO_DATOS") or base_dir() / "datos")
DB_PATH = DATA_DIR / "inventario.db"
FOTOS_DIR = DATA_DIR / "fotos"
CONFIG_PATH = DATA_DIR / "config.json"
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
CREATE TABLE IF NOT EXISTS recordatorios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    texto       TEXT NOT NULL,
    nota        TEXT DEFAULT '',
    creado      TEXT NOT NULL,
    resuelto    INTEGER NOT NULL DEFAULT 0,
    resuelto_en TEXT
);
"""


def ahora() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def conectar() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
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


MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
         "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


# ---------------------------------------------------------------- API para la UI
def _version_tuple(v: str):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


class Api:
    def __init__(self):
        with conectar() as con:
            con.executescript(ESQUEMA)
            # migración: bases creadas antes de existir las fotos
            cols = [r["name"] for r in con.execute("PRAGMA table_info(productos)")]
            if "foto" not in cols:
                con.execute("ALTER TABLE productos ADD COLUMN foto TEXT")
        FOTOS_DIR.mkdir(parents=True, exist_ok=True)
        self.cambios = 0          # sube cada vez que el celular cambia algo; la UI lo consulta
        self.puerto = None
        self._url_update = None
        self.token = self._leer_token()

    def _leer_token(self) -> str:
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["token"]
        except (OSError, ValueError, KeyError):
            token = secrets.token_urlsafe(12)
            CONFIG_PATH.write_text(json.dumps({"token": token}), encoding="utf-8")
            return token

    def iniciar_servidor(self):
        self.puerto = servidor.iniciar(self, FOTOS_DIR, Path(recurso("ui/movil.html")), self.token)

    # ---------- celular / fotos
    def ping(self):
        return self.cambios

    def info_movil(self):
        if not self.puerto:
            return {"ok": False, "error": "No se pudo abrir el servidor (puertos ocupados)"}
        url = f"http://{servidor.ip_local()}:{self.puerto}/m?t={self.token}"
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
        bat.write_text(
            "@echo off\r\nping 127.0.0.1 -n 3 >nul\r\n"
            f'move /y "{nuevo}" "{exe}" >nul\r\nstart "" "{exe}"\r\ndel "%~f0"\r\n', encoding="utf-8")
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen(["cmd", "/c", str(bat)], env=env, creationflags=0x08000008)  # DETACHED | NO_WINDOW
        threading.Timer(0.5, lambda: os._exit(0)).start()
        return {"ok": True}

    # ---------- productos
    def listar_productos(self, q: str = ""):
        q = f"%{(q or '').strip()}%"
        with conectar() as con:
            return filas(con.execute(
                """SELECT * FROM productos
                   WHERE activo = 1 AND (nombre LIKE ? OR codigo LIKE ? OR categoria LIKE ?)
                   ORDER BY nombre COLLATE NOCASE""", (q, q, q)))

    def guardar_producto(self, p: dict):
        nombre = (p.get("nombre") or "").strip()
        if not nombre:
            return {"ok": False, "error": "El nombre es obligatorio"}
        codigo = (p.get("codigo") or "").strip() or None
        datos = (codigo, nombre, (p.get("categoria") or "").strip(),
                 float(p.get("costo") or 0), float(p.get("precio") or 0),
                 int(p.get("stock_min") or 0))
        try:
            with conectar() as con:
                if p.get("id"):
                    con.execute("""UPDATE productos SET codigo=?, nombre=?, categoria=?, costo=?,
                                   precio=?, stock_min=?, actualizado=? WHERE id=?""",
                                (*datos, ahora(), int(p["id"])))
                else:
                    cur = con.execute("""INSERT INTO productos
                        (codigo, nombre, categoria, costo, precio, stock_min, stock, creado, actualizado)
                        VALUES (?,?,?,?,?,?,0,?,?)""", (*datos, ahora(), ahora()))
                    inicial = int(p.get("stock") or 0)
                    if inicial > 0:
                        self._entrada(con, cur.lastrowid, inicial, datos[3], "Stock inicial")
                    self.cambios += 1
                    return {"ok": True, "id": cur.lastrowid}
            return {"ok": True}
        except sqlite3.IntegrityError:
            return {"ok": False, "error": f"Ya existe un producto con el código «{codigo}»"}

    def eliminar_producto(self, pid: int):
        with conectar() as con:
            # Se archiva (no se borra) para no romper el historial de ventas.
            con.execute("UPDATE productos SET activo=0, codigo=NULL, actualizado=? WHERE id=?",
                        (ahora(), int(pid)))
        return {"ok": True}

    def _entrada(self, con, pid, cantidad, costo, nota):
        con.execute("INSERT INTO entradas (producto_id, cantidad, costo_unit, nota, fecha) VALUES (?,?,?,?,?)",
                    (pid, cantidad, costo, nota, ahora()))
        con.execute("UPDATE productos SET stock = stock + ?, actualizado=? WHERE id=?",
                    (cantidad, ahora(), pid))

    def entrada_stock(self, pid: int, cantidad: int, costo=None, nota: str = ""):
        cantidad = int(cantidad or 0)
        if cantidad == 0:
            return {"ok": False, "error": "La cantidad no puede ser 0"}
        with conectar() as con:
            prod = con.execute("SELECT * FROM productos WHERE id=?", (int(pid),)).fetchone()
            if not prod:
                return {"ok": False, "error": "Producto no encontrado"}
            if prod["stock"] + cantidad < 0:
                return {"ok": False, "error": "El ajuste dejaría el stock en negativo"}
            costo = float(costo) if costo not in (None, "") else prod["costo"]
            self._entrada(con, prod["id"], cantidad, costo, nota or ("Ajuste" if cantidad < 0 else "Entrada"))
            if cantidad > 0 and costo != prod["costo"]:
                con.execute("UPDATE productos SET costo=? WHERE id=?", (costo, prod["id"]))
        return {"ok": True}

    def listar_entradas(self, limite: int = 50):
        with conectar() as con:
            return filas(con.execute(
                """SELECT e.*, p.nombre FROM entradas e JOIN productos p ON p.id = e.producto_id
                   ORDER BY e.id DESC LIMIT ?""", (int(limite),)))

    # ---------- ventas
    def registrar_venta(self, items: list, nota: str = ""):
        if not items:
            return {"ok": False, "error": "La venta no tiene productos"}
        with conectar() as con:
            total = costo_total = 0.0
            lineas = []
            for it in items:
                prod = con.execute("SELECT * FROM productos WHERE id=? AND activo=1",
                                   (int(it["id"]),)).fetchone()
                cant = int(it.get("cantidad") or 0)
                if not prod or cant <= 0:
                    return {"ok": False, "error": "Hay un producto inválido en la venta"}
                if prod["stock"] < cant:
                    return {"ok": False, "error": f"Stock insuficiente de «{prod['nombre']}» (quedan {prod['stock']})"}
                precio = float(it.get("precio", prod["precio"]))
                lineas.append((prod, cant, precio))
                total += precio * cant
                costo_total += prod["costo"] * cant
            cur = con.execute("INSERT INTO ventas (fecha, total, costo, nota) VALUES (?,?,?,?)",
                              (ahora(), round(total, 2), round(costo_total, 2), nota or ""))
            vid = cur.lastrowid
            for prod, cant, precio in lineas:
                con.execute("""INSERT INTO venta_items (venta_id, producto_id, nombre, cantidad,
                               precio_unit, costo_unit, subtotal) VALUES (?,?,?,?,?,?,?)""",
                            (vid, prod["id"], prod["nombre"], cant, precio, prod["costo"], round(precio * cant, 2)))
                con.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?",
                            (cant, ahora(), prod["id"]))
        return {"ok": True, "id": vid, "total": round(total, 2)}

    def anular_venta(self, vid: int):
        with conectar() as con:
            v = con.execute("SELECT * FROM ventas WHERE id=?", (int(vid),)).fetchone()
            if not v or v["anulada"]:
                return {"ok": False, "error": "La venta no existe o ya está anulada"}
            for it in con.execute("SELECT * FROM venta_items WHERE venta_id=?", (v["id"],)).fetchall():
                con.execute("UPDATE productos SET stock = stock + ? WHERE id=?", (it["cantidad"], it["producto_id"]))
            con.execute("UPDATE ventas SET anulada=1 WHERE id=?", (v["id"],))
        return {"ok": True}

    def listar_ventas(self, q: str = "", limite: int = 200):
        q = (q or "").strip()
        with conectar() as con:
            if q:
                ventas = filas(con.execute(
                    """SELECT DISTINCT v.* FROM ventas v JOIN venta_items i ON i.venta_id = v.id
                       WHERE i.nombre LIKE ? OR v.nota LIKE ? OR v.fecha LIKE ? OR CAST(v.id AS TEXT) = ?
                       ORDER BY v.id DESC LIMIT ?""", (f"%{q}%", f"%{q}%", f"{q}%", q.lstrip("#"), int(limite))))
            else:
                ventas = filas(con.execute("SELECT * FROM ventas ORDER BY id DESC LIMIT ?", (int(limite),)))
            for v in ventas:
                v["items"] = filas(con.execute("SELECT nombre, cantidad, precio_unit, subtotal FROM venta_items WHERE venta_id=?", (v["id"],)))
        return ventas

    # ---------- reportes
    def resumen(self, periodo: str = "dia", ref: str | None = None):
        desde, hasta, etiqueta, gran = rango_periodo(periodo, ref)
        fmt = {"hora": "%H", "dia": "%d", "mes": "%m"}[gran]
        with conectar() as con:
            tot = dict(con.execute(
                """SELECT COUNT(*) AS ventas, COALESCE(SUM(total),0) AS total, COALESCE(SUM(costo),0) AS costo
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
        # serie completa (con ceros) para el gráfico
        if gran == "hora":
            claves = [f"{h:02d}" for h in range(24)]
            etiquetas = [f"{h}h" for h in range(24)]
        elif gran == "dia":
            n = (dt.date.fromisoformat(hasta) - dt.date.fromisoformat(desde)).days
            claves = [f"{d:02d}" for d in range(1, n + 1)]
            etiquetas = [str(d) for d in range(1, n + 1)]
        else:
            m0 = int(desde[5:7])
            cant = 3 if periodo == "trimestre" else 12
            claves = [f"{m:02d}" for m in range(m0, m0 + cant)]
            etiquetas = [MESES[m - 1][:3] for m in range(m0, m0 + cant)]
        serie = [{"k": e, "v": round(serie_raw.get(c, 0) or 0, 2)} for c, e in zip(claves, etiquetas)]
        tot["unidades"] = unidades
        tot["ganancia"] = round(tot["total"] - tot["costo"], 2)
        tot["ticket"] = round(tot["total"] / tot["ventas"], 2) if tot["ventas"] else 0
        return {"periodo": periodo, "etiqueta": etiqueta, "desde": desde, "hasta": hasta,
                "totales": tot, "serie": serie, "top": top}

    def tablero(self):
        hoy = dt.date.today().isoformat()
        res = {"dia": self.resumen("dia", hoy)["totales"]}
        with conectar() as con:
            res["bajo_stock"] = filas(con.execute(
                "SELECT id, nombre, stock, stock_min FROM productos WHERE activo=1 AND stock <= stock_min ORDER BY stock"))
            inv = con.execute(
                """SELECT COALESCE(SUM(stock*costo),0) AS invertido, COALESCE(SUM(stock*precio),0) AS a_precio,
                          COALESCE(SUM(stock),0) AS unidades, COUNT(*) AS productos
                   FROM productos WHERE activo=1""").fetchone()
            res.update(dict(inv))
        res["recordatorios"] = self.listar_recordatorios()
        return res

    # ---------- recordatorios (productos que no hay y hay que conseguir)
    def listar_recordatorios(self, q: str = ""):
        with conectar() as con:
            return filas(con.execute(
                """SELECT * FROM recordatorios WHERE resuelto=0 AND (texto LIKE ? OR nota LIKE ?)
                   ORDER BY id DESC""", (f"%{q or ''}%", f"%{q or ''}%")))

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
        nombre = {"dia": "Diario", "mes": "Mensual", "trimestre": "Trimestral", "anio": "Anual"}[periodo]
        archivo = VAULT_REPORTES / f"{r['desde']} {nombre}.md"
        top = "\n".join(f"| {p['nombre']} | {p['unidades']} | {p['total']:,.2f} |" for p in r["top"]) or "| — | — | — |"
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

Volver a [[Inicio]]
""", encoding="utf-8")
        return {"ok": True, "ruta": str(archivo)}

    def carpeta_datos(self):
        return str(DATA_DIR)


def main():
    api = Api()
    api.iniciar_servidor()
    webview.create_window(APP_NAME, url=recurso("ui/index.html"), js_api=api,
                          width=1200, height=800, min_size=(900, 600))
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
