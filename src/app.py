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
import unicodedata
import urllib.request
import uuid
import datetime as dt
from pathlib import Path

import segno
import webview

import servidor

APP_NAME = "Inventario"
VERSION = "1.3.1"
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


def ahora() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def normalizar(s: str) -> str:
    """Minúsculas y sin tildes, para buscar sin importar cómo se escriba."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def nombre_completo(tipo: str, refs: list) -> str:
    return f"{tipo} · {', '.join(refs)}" if refs else tipo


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
            # migración: productos sin tipo → el tipo es su nombre; productos sin código → código automático
            for p in con.execute("SELECT id, nombre, categoria FROM productos WHERE tipo_id IS NULL").fetchall():
                con.execute("UPDATE productos SET tipo_id=? WHERE id=?",
                            (self._tipo_id(con, p["nombre"], p["categoria"]), p["id"]))
            for p in con.execute("SELECT id, nombre FROM productos WHERE activo=1 AND (codigo IS NULL OR codigo='')").fetchall():
                con.execute("UPDATE productos SET codigo=? WHERE id=?", (self._nuevo_codigo(con, p["nombre"]), p["id"]))
        FOTOS_DIR.mkdir(parents=True, exist_ok=True)
        self.cambios = 0          # sube cada vez que el celular cambia algo; la UI lo consulta
        self.cambios_ventas = 0   # sube con cada venta nueva o anulada; el celular lo consulta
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

    def info_movil(self, pid: int | None = None):
        """QR para abrir la página del celular. Con `pid`, el QR abre directo la foto de ese producto."""
        if not self.puerto:
            return {"ok": False, "error": "No se pudo abrir el servidor (puertos ocupados)"}
        url = f"http://{servidor.ip_local()}:{self.puerto}/m?t={self.token}"
        if pid:
            url += f"&p={int(pid)}"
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
                texto = normalizar(" ".join([p["tipo"], p["categoria"], p["codigo"] or "", *p["refs"]]))
                ubic = normalizar(p.get("ubicacion") or "")
                # la ubicación cuenta solo si se escribe completa (b2, #1, #1-a1), para no mezclarla con referencias (a12)
                partes = {ubic, *ubic.split("-")} if ubic else set()
                return all(t in texto or t in partes for t in tokens)
            prods = [p for p in prods if coincide(p)]
        prods.sort(key=lambda p: (normalizar(p["tipo"]), normalizar(", ".join(p["refs"]))))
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

    def guardar_producto(self, p: dict):
        tipo = " ".join((p.get("tipo") or p.get("nombre") or "").split())
        if not tipo:
            return {"ok": False, "error": "El tipo de producto es obligatorio"}
        refs = p.get("refs")
        if isinstance(refs, str):
            refs = [r for r in refs.split(",")]
        ubic = re.sub(r"\s+", "", str(p.get("ubicacion") or "")).upper()
        if ubic:
            # mesa: «B2» · vitrina: «#1-A1» (vitrina 1, columna A, piso 1)
            m = re.fullmatch(r"(?:#?(\d{1,3})-?)?([A-Z]{1,2}\d{1,3})", ubic)
            if not m or (m.group(1) and int(m.group(1)) == 0):
                return {"ok": False, "error": "Ubicación: letra de la columna + número del piso (ej.: B2). En vitrina: #1-A1"}
            ubic = (f"#{int(m.group(1))}-" if m.group(1) else "") + m.group(2)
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
                con.execute("""UPDATE productos SET tipo_id=?, nombre=?, costo=?, precio=?, stock_min=?,
                               actualizado=? WHERE id=?""", (*valores, ahora(), pid))
            else:
                pid = con.execute(
                    """INSERT INTO productos (tipo_id, nombre, costo, precio, stock_min, codigo, stock, creado, actualizado)
                       VALUES (?,?,?,?,?,?,0,?,?)""", (*valores, self._nuevo_codigo(con, tipo), ahora(), ahora())).lastrowid
                inicial = int(p.get("stock") or 0)
                if inicial > 0:
                    self._entrada(con, pid, inicial, valores[2], "Stock inicial")
            if refs is not None:
                self._poner_refs(con, pid, refs)
            if "ubicacion" in p:
                con.execute("UPDATE productos SET ubicacion=? WHERE id=?", (ubic, pid))
        return {"ok": True, "id": pid}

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
        return {"ok": True}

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
            # Se archiva (no se borra) para no romper el historial de ventas.
            con.execute("UPDATE productos SET activo=0, codigo=NULL, actualizado=? WHERE id=?",
                        (ahora(), int(pid)))
        return {"ok": True}

    def _entrada(self, con, pid, cantidad, costo, nota):
        precio = con.execute("SELECT precio FROM productos WHERE id=?", (pid,)).fetchone()["precio"]
        con.execute("INSERT INTO entradas (producto_id, cantidad, costo_unit, precio_unit, nota, fecha) VALUES (?,?,?,?,?,?)",
                    (pid, cantidad, costo, precio, nota, ahora()))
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
    def registrar_venta(self, items: list, nota: str = "", metodo: str = "", descuento: float = 0):
        """Una venta puede tener varios productos (un "pack"): 1 vidrio + 1 estuche + 1 cargador."""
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
                    return {"ok": False, "error": f"Stock insuficiente de «{nom}» (quedan {prod['stock']})"}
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
            cur = con.execute("INSERT INTO ventas (fecha, total, costo, nota, metodo_pago, descuento) VALUES (?,?,?,?,?,?)",
                              (ahora(), round(total, 2), round(costo_total, 2), nota or "", metodo, descuento))
            vid = cur.lastrowid
            for prod, cant, precio, nom in lineas:
                con.execute("""INSERT INTO venta_items (venta_id, producto_id, nombre, cantidad,
                               precio_unit, costo_unit, subtotal) VALUES (?,?,?,?,?,?,?)""",
                            (vid, prod["id"], nom, cant, precio, prod["costo"], round(precio * cant, 2)))
                con.execute("UPDATE productos SET stock = stock - ?, actualizado=? WHERE id=?",
                            (cant, ahora(), prod["id"]))
        self.cambios_ventas += 1
        return {"ok": True, "id": vid, "total": round(total, 2)}

    def guardar_comprobante(self, vid: int, datos: bytes):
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
        self.cambios += 1
        return {"ok": True, "comprobante": nombre}

    def metodos_pago(self):
        """Métodos fijos + los "otros" que ya se hayan usado (para autocompletar)."""
        fijos = ["Efectivo", "Nequi", "Nu", "Bancolombia"]
        with conectar() as con:
            otros = [r[0] for r in con.execute(
                "SELECT DISTINCT metodo_pago FROM ventas WHERE metodo_pago IS NOT NULL AND metodo_pago != ''")]
        return {"fijos": fijos, "otros": sorted({o for o in otros if o not in fijos}, key=str.lower)}

    def anular_venta(self, vid: int):
        self.cambios_ventas += 1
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
                       WHERE i.nombre LIKE ? OR v.nota LIKE ? OR v.metodo_pago LIKE ? OR v.fecha LIKE ?
                             OR CAST(v.id AS TEXT) = ?
                       ORDER BY v.id DESC LIMIT ?""", (f"%{q}%", f"%{q}%", f"%{q}%", f"{q}%", q.lstrip("#"), int(limite))))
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
                "totales": tot, "serie": serie, "top": top, "por_metodo": por_metodo}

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
            filas_ = [f for f in filas_ if all(t in normalizar(f"{f['producto']} {f['codigo']} {f['nota']}") for t in tokens)]
        filas_.sort(key=lambda f: (f["fecha"], f["id_mov"]), reverse=True)
        dias = {}
        for f in filas_:
            dias.setdefault(f["fecha"][:10], []).append(f)
        resumen_dias = [{"fecha": d, **self._totales_registro(fs), "registros": fs} for d, fs in dias.items()]
        return {"periodo": periodo, "etiqueta": etiqueta, "desde": desde, "hasta": hasta,
                "totales": self._totales_registro(filas_), "dias": resumen_dias}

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

    def tablero(self):
        hoy = dt.date.today().isoformat()
        res = {"dia": self.resumen("dia", hoy)["totales"]}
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

    def carpeta_datos(self):
        return str(DATA_DIR)


def main():
    if getattr(sys, "frozen", False):
        # restos de una actualización que no terminó (si el script ya no está corriendo)
        exe = Path(sys.executable).resolve()
        if not exe.with_name("actualizar.bat").exists():
            exe.with_name("Inventario_nuevo.exe").unlink(missing_ok=True)
    api = Api()
    api.iniciar_servidor()
    webview.create_window(APP_NAME, url=recurso("ui/index.html"), js_api=api,
                          width=1200, height=800, min_size=(900, 600))
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
