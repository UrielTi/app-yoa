"""Servidor para los celulares: en el Wi-Fi de la tienda (HTTP) y de lejos por Tailscale (HTTPS).

- Sirve la app del celular (/m) y la API /api/v1. Cada celular emparejado manda
  `Authorization: Bearer <token>`; el PC guarda solo el hash del token y el rol (dueño o vendedora).
- El rol se hace cumplir aquí: la vendedora recibe 403 en el mes, las facturas y las deudas.
- Toda escritura lleva un `uid`: si llega repetida (reintento por mala señal) se devuelve la misma
  respuesta sin registrar dos veces. Las escrituras pasan por los mismos métodos de `Api` que usa el PC.
- El QR viejo (token único de config.json) sigue sirviendo UNA versión más, solo para lo que hacía
  (buscar, fotos y comprobantes) y con el aviso «Empareja este celular». El PC lo sigue usando para ver las fotos.
- No sale a internet: escucha en la red local y en la red privada de Tailscale.
- La conexión se reutiliza (HTTP/1.1): antes de responder un error se lee y bota lo que mandó el celular,
  para que esos bytes no dañen la petición siguiente (el service worker no se instalaba por eso en Moviltec).
- Los puertos no cambian: si están ocupados (la app anterior se está cerrando) se espera a que se liberen.
"""
import json
import re
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PUERTO, PUERTO_HTTPS = 8765, 9765   # fijos: los celulares guardan la dirección
MAX_FOTO = 12 * 1024 * 1024        # QR viejo (el celular ya la reduce a ~300 KB)
MAX_FOTO_V1 = 2 * 1024 * 1024      # celulares emparejados: el celular la reduce antes de subirla
MAX_JSON_V1 = 3 * 1024 * 1024      # un pago con la foto del comprobante adentro (base64)
NOMBRE_FOTO = re.compile(r"^[\w.-]+\.jpg$")
UID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
INTENTOS_MAX = 5                   # códigos equivocados por minuto y por dirección
SOLO_DUENO = {"/api/v1/mes", "/api/v1/facturas", "/api/v1/deudas", "/api/v1/factura-foto",
              "/api/v1/pagar-factura", "/api/v1/pagar-deuda"}

# archivos de la app del celular: ruta → (archivo dentro de ui/, tipo, caché)
ARCHIVOS = {
    "/icono.ico": ("icono.ico", "image/x-icon", "max-age=86400"),
    "/icono-180.png": ("icono-180.png", "image/png", "max-age=86400"),
    "/icono.png": ("icono.png", "image/png", "max-age=86400"),
    "/logo.png": ("logo.png", "image/png", "max-age=86400"),
    "/celular.js": ("celular/celular.js", "text/javascript; charset=utf-8", "no-cache"),
    "/celular.css": ("celular/celular.css", "text/css; charset=utf-8", "no-cache"),
    "/iconos.js": ("iconos.js", "text/javascript; charset=utf-8", "no-cache"),
    "/deudas-datos.js": ("deudas-datos.js", "text/javascript; charset=utf-8", "no-cache"),
    "/sw.js": ("celular/sw.js", "text/javascript; charset=utf-8", "no-cache"),
    "/manifest.webmanifest": ("celular/manifest.webmanifest", "application/manifest+json", "no-cache"),
}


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


class _Intentos:
    """Cuenta los códigos equivocados por dirección (5 por minuto)."""

    def __init__(self):
        self.fallos = {}
        self.lock = threading.Lock()

    def bloqueado(self, ip: str) -> bool:
        with self.lock:
            ahora = time.monotonic()
            self.fallos[ip] = [t for t in self.fallos.get(ip, []) if ahora - t < 60]
            return len(self.fallos[ip]) >= INTENTOS_MAX

    def fallo(self, ip: str):
        with self.lock:
            self.fallos.setdefault(ip, []).append(time.monotonic())


def _manejador(api, fotos_dir: Path, ui_dir: Path, token: str):
    """La clase que atiende cada petición (la misma para HTTP en el local y HTTPS de lejos)."""
    intentos = _Intentos()
    version = lambda: str(api.negocio().get("version") or "") if api is not None else ""
    pagina_vieja = ui_dir / "movil.html"
    pagina = ui_dir / "celular" / "index.html"

    class Manejador(BaseHTTPRequestHandler):
        server_version = "SCMoviltec"
        protocol_version = "HTTP/1.1"   # la conexión se reutiliza: de lejos (TLS) cada conexión nueva cuesta
        timeout = 30                    # un celular que se va de la red no deja hilos colgados

        def log_message(self, *a):  # silencio
            pass

        # ---------- utilidades
        def parse_request(self):
            self._cuerpo_leido = False   # una misma conexión atiende varias peticiones
            return super().parse_request()

        def _descartar_cuerpo(self):
            """Lee y bota lo que mandó el celular y nadie leyó (p. ej. antes de un 401): con la conexión
            reutilizada, esos bytes quedarían pegados a la petición siguiente y la dañarían."""
            if getattr(self, "_cuerpo_leido", True):
                return
            self._cuerpo_leido = True
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n > MAX_FOTO or n < 0:
                self.close_connection = True   # demasiado para leerlo: se cierra la conexión
            elif n > 0:
                self.rfile.read(n)

        @property
        def ip(self) -> str:
            return self.client_address[0]

        def _legado(self, query) -> bool:
            """El token del QR viejo (también lo usa el PC para mostrar las fotos)."""
            t = self.headers.get("X-Token") or (query.get("t") or [""])[0]
            return bool(token) and t == token

        def _celular(self):
            """El celular emparejado que hace la petición, o None."""
            if api is None:
                return None
            auth = self.headers.get("Authorization") or ""
            if not auth.startswith("Bearer "):
                return None
            return api.celular_por_token(auth[7:].strip(), self.ip)

        def _cors(self):
            origen = self.headers.get("Origin")
            if origen and api is not None and origen in [d for d in api.direcciones().values() if d]:
                self.send_header("Access-Control-Allow-Origin", origen)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Uid")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Max-Age", "600")

        def _json(self, codigo, obj):
            self._descartar_cuerpo()
            cuerpo = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(cuerpo)

        def _archivo(self, ruta: Path, tipo: str, cache: str = "no-store", datos: bytes | None = None):
            self._descartar_cuerpo()
            datos = ruta.read_bytes() if datos is None else datos
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", cache)
            self._cors()
            self.end_headers()
            self.wfile.write(datos)

        def _cuerpo(self, maximo: int):
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                largo = 0
            if largo <= 0 or largo > maximo:
                return None   # _json lo bota (o cierra la conexión si es enorme)
            self._cuerpo_leido = True
            return self.rfile.read(largo)

        def do_OPTIONS(self):
            self._descartar_cuerpo()
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        # ---------- GET
        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/", "/m"):
                # el QR viejo abre la página de antes (con su aviso); todo lo demás, la app nueva
                return self._archivo(pagina_vieja if self._legado(q) else pagina, "text/html; charset=utf-8", "no-cache")
            if u.path == "/sw.js" and (ui_dir / "celular" / "sw.js").is_file():
                # la versión de la app va adentro: al actualizar el PC, el celular baja la app nueva completa
                texto = (ui_dir / "celular" / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", version())
                return self._archivo(ui_dir / "celular" / "sw.js", "text/javascript; charset=utf-8", "no-cache", texto.encode())
            if u.path in ARCHIVOS:
                nombre, tipo, cache = ARCHIVOS[u.path]
                if (ui_dir / nombre).is_file():
                    return self._archivo(ui_dir / nombre, tipo, cache)
            if u.path.startswith("/fotos/"):
                if not (self._legado(q) or self._celular()):
                    return self._json(401, {"ok": False, "error": "Este celular no está conectado"})
                nombre = u.path[len("/fotos/"):]
                ruta = fotos_dir / nombre
                if NOMBRE_FOTO.match(nombre) and ruta.is_file():
                    return self._archivo(ruta, "image/jpeg", "private, max-age=31536000, immutable")
                return self._json(404, {"ok": False, "error": "No encontrado"})
            if u.path == "/api/v1/hola":   # público: «¿hay un SCMoviltec aquí?» (una sola app abierta, el celular)
                return self._json(200, {"app": "scmoviltec", "version": version()})
            if u.path.startswith("/api/v1/"):
                return self._get_v1(u.path, q)
            if u.path.startswith("/api/"):
                return self._get_viejo(u.path, q)
            self._json(404, {"ok": False, "error": "No encontrado"})

        def _get_viejo(self, ruta, q):
            if not self._legado(q):
                return self._json(401, {"ok": False, "error": "Token inválido. Escanea de nuevo el QR."})
            if ruta == "/api/productos":
                prods = api.listar_productos((q.get("q") or [""])[0])
                return self._json(200, [{k: p[k] for k in ("id", "nombre", "tipo", "refs", "ubicacion", "codigo", "stock", "foto")} for p in prods])
            if ruta == "/api/ventas":
                return self._json(200, api.ventas_para_movil(40))
            if ruta == "/api/version-ventas":
                return self._json(200, {"version": api.cambios_ventas, "pedido": api.estado_pedido()})
            self._json(404, {"ok": False, "error": "No encontrado"})

        def _get_v1(self, ruta, q):
            d = self._celular()
            if not d:
                return self._json(401, {"ok": False, "error": "Este celular no está conectado. Pídele al dueño un código nuevo.", "emparejar": True})
            if ruta in SOLO_DUENO and d["rol"] != "dueno":
                return self._json(403, {"ok": False, "error": "Esto solo lo ve el dueño"})
            p = lambda k, v="": (q.get(k) or [v])[0]
            rol = d["rol"]
            vistas = {
                "/api/v1/yo": lambda: api.movil_yo(d, self.ip),
                "/api/v1/hoy": lambda: api.movil_hoy(rol),
                "/api/v1/productos": lambda: api.movil_productos(p("q"), rol),
                "/api/v1/mes": api.movil_mes,
                "/api/v1/facturas": api.movil_facturas,
                "/api/v1/deudas": api.deudas_lista,
                "/api/v1/avisos": lambda: api.movil_avisos(rol),
                "/api/v1/pulso": lambda: {"version": api.cambios_ventas, "pedido": api.estado_pedido(), "tema": api.preferencias().get("tema") or "",
                                         "app": version()},
                "/api/v1/negocio": api.negocio,
                "/api/v1/resumen": lambda: api.resumen_contrato(p("periodo", "dia"), p("fecha"), rol),
            }
            if ruta not in vistas:
                return self._json(404, {"ok": False, "error": "No encontrado"})
            r = vistas[ruta]()
            self._json(400 if isinstance(r, dict) and r.get("ok") is False else 200, r)

        # ---------- POST
        def do_POST(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/v1/emparejar":
                return self._emparejar()
            if u.path == "/api/v1/emparejar/elegir":
                return self._emparejar(elegir=True)
            if u.path.startswith("/api/v1/"):
                return self._post_v1(u.path, q)
            return self._post_viejo(u.path, q)

        def _emparejar(self, elegir: bool = False):
            """Canjea el código. `anterior` = la llave que ya tenía este celular (si sigue sirviendo, es el
            mismo celular: no se duplica). `dispositivo` = el que eligió en «Este celular ya estaba conectado».
            Con `elegir`, solo lista los celulares de ese rol para elegir (el código no se gasta)."""
            if intentos.bloqueado(self.ip):
                return self._json(429, {"ok": False, "error": "Demasiados intentos. Espera un minuto y vuelve a escanear el código."})
            cuerpo = self._cuerpo(4096)
            try:
                d = json.loads(cuerpo or b"{}")
                if not isinstance(d, dict):
                    raise ValueError
            except ValueError:
                d = {}
            codigo = str(d.get("codigo") or "")
            if elegir:
                r = api.celulares_elegibles(codigo)
            else:
                r = api.emparejar(codigo, self.ip, anterior=str(d.get("anterior") or ""), dispositivo=d.get("dispositivo"))
            if not r.get("ok"):
                intentos.fallo(self.ip)
                return self._json(400, r)
            self._json(200, r)

        def _post_viejo(self, ruta, q):
            if not self._legado(q):
                return self._json(401, {"ok": False, "error": "Token inválido. Escanea de nuevo el QR."})
            cuerpo = self._cuerpo(MAX_FOTO)
            if cuerpo is None:
                return self._json(413, {"ok": False, "error": "Archivo vacío o demasiado grande"})
            try:
                if ruta == "/api/producto":
                    nombre = (json.loads(cuerpo).get("nombre") or "").strip()
                    r = api.guardar_producto({"nombre": nombre})
                    if r.get("ok"):
                        api.cambios += 1  # avisa a la PC que el celular creó algo
                    return self._json(200, r)
                if ruta == "/api/foto":
                    return self._json(200, api.guardar_foto(int((q.get("id") or ["0"])[0]), cuerpo))
                if ruta == "/api/comprobante":
                    vid = int((q.get("id") or ["0"])[0])
                    if (q.get("o") or [""])[0] == "rapido":
                        return self._json(200, api.rapido_guardar_comprobante(vid, cuerpo))
                    return self._json(200, api.guardar_comprobante(vid, cuerpo))
            except (ValueError, KeyError, AttributeError):
                return self._json(400, {"ok": False, "error": "Solicitud inválida"})
            self._json(404, {"ok": False, "error": "No encontrado"})

        def _post_v1(self, ruta, q):
            d = self._celular()
            if not d:
                return self._json(401, {"ok": False, "error": "Este celular no está conectado. Pídele al dueño un código nuevo.", "emparejar": True})
            if ruta in SOLO_DUENO and d["rol"] != "dueno":
                return self._json(403, {"ok": False, "error": "Esto solo lo puede hacer el dueño"})
            binario = ruta in ("/api/v1/foto", "/api/v1/comprobante", "/api/v1/factura-foto")
            cuerpo = self._cuerpo(MAX_FOTO_V1 if binario else MAX_JSON_V1)
            if cuerpo is None:
                return self._json(413, {"ok": False, "error": "La foto pesa más de 2 MB o no llegó. Vuelve a tomarla." if binario
                                        else "La petición llegó vacía o es demasiado grande"})
            try:
                datos = {} if binario else json.loads(cuerpo)
                if not isinstance(datos, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"ok": False, "error": "Solicitud inválida"})
            uid = self.headers.get("X-Uid") or str(datos.get("uid") or "")
            if not UID.match(uid):
                return self._json(400, {"ok": False, "error": "Falta el identificador de la petición (uid)"})
            n = lambda k: int((q.get(k) or ["0"])[0])
            acciones = {
                "/api/v1/vender": lambda: api.movil_vender(datos.get("items"), datos.get("metodo", ""), datos.get("descuento", 0), datos.get("nota", "")),
                "/api/v1/producto": lambda: api.movil_registrar_producto(datos, d["rol"]),
                "/api/v1/foto": lambda: self._con_log(api.guardar_foto(n("id"), cuerpo), "foto", f"Tomó la foto del producto #{n('id')}", "inventario"),
                "/api/v1/comprobante": lambda: (api.rapido_guardar_comprobante(n("id"), cuerpo) if (q.get("o") or [""])[0] == "rapido"
                                                else api.guardar_comprobante(n("id"), cuerpo)),
                "/api/v1/factura-foto": lambda: api.movil_foto_factura(n("id"), cuerpo),
                "/api/v1/pagar-factura": lambda: api.movil_pagar_factura(int(datos.get("id") or 0), datos.get("monto"), datos.get("metodo", "Efectivo")),
                "/api/v1/pagar-deuda": lambda: api.movil_pagar_deuda(int(datos.get("id") or 0), datos.get("monto"), str(datos.get("periodo") or ""),
                                                                     datos.get("metodo", "Efectivo"), datos.get("foto") or ""),
            }
            if ruta not in acciones:
                return self._json(404, {"ok": False, "error": "No encontrado"})
            try:
                with api.escritura:   # de a una: el reintento con el mismo uid espera y recibe la misma respuesta
                    previa = api.peticion_previa(uid, d["id"])
                    if previa is not None:
                        return self._json(200, {**previa, "repetida": True})
                    with api.como_celular(d):
                        r = acciones[ruta]()
                    api.guardar_peticion(uid, d["id"], ruta, r)
            except (ValueError, KeyError, TypeError):
                return self._json(400, {"ok": False, "error": "Solicitud inválida"})
            self._json(200, r)

        @staticmethod
        def _con_log(r, tipo, texto, origen):
            if r.get("ok"):
                api.anotar_celular(tipo, texto, origen)
            return r

    return Manejador


class _Servidor(ThreadingHTTPServer):
    # En Windows, SO_REUSEADDR deja que dos apps abiertas compartan el puerto y las fotos
    # lleguen a la equivocada: se pide el puerto en exclusiva y, si está ocupado, se usa el siguiente.
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _ServidorHTTPS(_Servidor):
    """HTTPS con el certificado de Tailscale. El saludo TLS se hace en el hilo de cada petición."""
    contexto: ssl.SSLContext = None

    def finish_request(self, request, client_address):
        request.settimeout(20)
        try:
            request = self.contexto.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        super().finish_request(request, client_address)


_estado = {"servidores": []}   # el manejador y los servidores ya abiertos


def _abrir(clase, manejador, puerto_pref, esperar: float = 0):
    """Abre el puerto de siempre. Si está ocupado, espera hasta `esperar` segundos a que se libere
    (la app anterior se está cerrando); solo entonces prueba los siguientes."""
    limite = time.monotonic() + esperar
    while True:
        try:
            srv = clase(("0.0.0.0", puerto_pref), manejador)
        except OSError:
            if time.monotonic() >= limite:
                break
            time.sleep(0.5)
            continue
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _estado["servidores"].append(srv)
        return srv, puerto_pref
    for puerto in range(puerto_pref + 1, puerto_pref + 10):
        try:
            srv = clase(("0.0.0.0", puerto), manejador)
        except OSError:
            continue
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _estado["servidores"].append(srv)
        return srv, puerto
    return None, None


def detener():
    """Cierra los servidores abiertos (para las pruebas; la app los cierra al salir)."""
    for srv in _estado["servidores"]:
        srv.shutdown()
        srv.server_close()
    _estado.update(servidores=[], https=None, puerto_https=None, manejador=None)


def iniciar(api, fotos_dir: Path, ui_dir: Path, token: str, puerto_pref: int = PUERTO, esperar: float = 0):
    """Arranca el servidor del Wi-Fi en un hilo. Devuelve el puerto usado (o None si falla)."""
    manejador = _manejador(api, fotos_dir, ui_dir, token)
    srv, puerto = _abrir(_Servidor, manejador, puerto_pref, esperar)
    if srv:
        _estado["manejador"] = manejador
    return puerto


def iniciar_https(api, crt: Path, key: Path, puerto_pref: int = PUERTO_HTTPS, esperar: float = 10):
    """Abre (o actualiza el certificado de) la dirección HTTPS para los celulares de lejos (Tailscale)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(crt), str(key))
    if _estado.get("https"):
        _estado["https"].contexto = ctx   # certificado renovado: las conexiones nuevas usan el nuevo
        return _estado["puerto_https"]
    if not _estado.get("manejador"):
        raise ValueError("el servidor del Wi-Fi no está abierto")
    clase = type("ServidorHTTPS", (_ServidorHTTPS,), {"contexto": ctx})
    srv, puerto = _abrir(clase, _estado["manejador"], puerto_pref, esperar)
    if not srv:
        raise OSError("puertos ocupados")
    _estado["https"], _estado["puerto_https"] = srv, puerto
    return puerto
