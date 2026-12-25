"""Servidor local (solo red Wi-Fi/LAN) para que el celular envíe fotos a la PC.

- Sirve la página móvil (/m) y una mini API protegida con un token que va en el QR.
- No sale a internet: escucha en la red local.
"""
import json
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

MAX_FOTO = 12 * 1024 * 1024  # 12 MB (el celular ya la reduce a ~300 KB)
NOMBRE_FOTO = re.compile(r"^[\w.-]+\.jpg$")


def ip_local() -> str:
    """IP de la PC dentro del Wi-Fi (no envía nada; solo consulta la ruta)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


ICONOS_MOVIL = {"/icono.ico": "image/x-icon", "/icono-180.png": "image/png", "/icono.png": "image/png"}


def iniciar(api, fotos_dir: Path, pagina_movil: Path, token: str, puerto_pref: int = 8765):
    """Arranca el servidor en un hilo. Devuelve el puerto usado (o None si falla)."""

    class Manejador(BaseHTTPRequestHandler):
        server_version = "Inventario"

        def log_message(self, *a):  # silencio
            pass

        # ---------- utilidades
        def _autorizado(self, query) -> bool:
            t = self.headers.get("X-Token") or (query.get("t") or [""])[0]
            return t == token

        def _json(self, codigo, obj):
            cuerpo = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(cuerpo)

        def _archivo(self, ruta: Path, tipo: str, cache: str = "no-store"):
            datos = ruta.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(datos)

        # ---------- GET
        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/", "/m"):
                return self._archivo(pagina_movil, "text/html; charset=utf-8")
            if u.path in ICONOS_MOVIL:   # el ícono de SC Móvil Tec (pestaña y pantalla de inicio del celular)
                return self._archivo(pagina_movil.parent / u.path[1:], ICONOS_MOVIL[u.path], "max-age=86400")
            if not self._autorizado(q):
                return self._json(401, {"ok": False, "error": "Token inválido. Escanea de nuevo el QR."})
            if u.path == "/api/productos":
                prods = api.listar_productos((q.get("q") or [""])[0])
                return self._json(200, [{k: p[k] for k in ("id", "nombre", "tipo", "refs", "ubicacion", "codigo", "stock", "foto")} for p in prods])
            if u.path == "/api/ventas":
                # ventas recientes de la PC y de Rápido, para adjuntar el comprobante desde el celular
                return self._json(200, api.ventas_para_movil(40))
            if u.path == "/api/version-ventas":
                # el celular lo consulta cada pocos segundos: aquí también va el comprobante que la PC está esperando
                return self._json(200, {"version": api.cambios_ventas, "pedido": api.estado_pedido()})
            if u.path.startswith("/fotos/"):
                nombre = u.path[len("/fotos/"):]
                ruta = fotos_dir / nombre
                if NOMBRE_FOTO.match(nombre) and ruta.is_file():
                    return self._archivo(ruta, "image/jpeg", "max-age=31536000, immutable")
            self._json(404, {"ok": False, "error": "No encontrado"})

        # ---------- POST
        def do_POST(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if not self._autorizado(q):
                return self._json(401, {"ok": False, "error": "Token inválido. Escanea de nuevo el QR."})
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                largo = 0
            if largo <= 0 or largo > MAX_FOTO:
                return self._json(413, {"ok": False, "error": "Archivo vacío o demasiado grande"})
            cuerpo = self.rfile.read(largo)
            try:
                if u.path == "/api/producto":
                    nombre = (json.loads(cuerpo).get("nombre") or "").strip()
                    r = api.guardar_producto({"nombre": nombre})
                    if r.get("ok"):
                        api.cambios += 1  # avisa a la PC que el celular creó algo
                    return self._json(200, r)
                if u.path == "/api/foto":
                    pid = int((q.get("id") or ["0"])[0])
                    return self._json(200, api.guardar_foto(pid, cuerpo))
                if u.path == "/api/comprobante":
                    vid = int((q.get("id") or ["0"])[0])
                    if (q.get("o") or [""])[0] == "rapido":
                        return self._json(200, api.rapido_guardar_comprobante(vid, cuerpo))
                    return self._json(200, api.guardar_comprobante(vid, cuerpo))
            except (ValueError, KeyError):
                return self._json(400, {"ok": False, "error": "Solicitud inválida"})
            self._json(404, {"ok": False, "error": "No encontrado"})

    class Servidor(ThreadingHTTPServer):
        # En Windows, SO_REUSEADDR deja que dos apps abiertas compartan el puerto y las fotos
        # lleguen a la equivocada: se pide el puerto en exclusiva y, si está ocupado, se usa el siguiente.
        allow_reuse_address = False

        def server_bind(self):
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    for puerto in range(puerto_pref, puerto_pref + 10):
        try:
            srv = Servidor(("0.0.0.0", puerto), Manejador)
        except OSError:
            continue
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return puerto
    return None
