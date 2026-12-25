"""Conexión de lejos con Tailscale (el mismo modelo de Moviltec taller, copiado aquí: no se importa de allá).

Tailscale crea una red privada entre el PC de la tienda y los celulares, aunque estén lejos
(datos móviles u otro Wi-Fi). No se abre nada a internet: solo los equipos de la misma cuenta se ven.

Para HTTPS se usa el certificado que da Tailscale para el nombre del PC (`pc-tienda.tuxxxx.ts.net`).
Es un certificado público normal: los celulares no instalan nada más. Se activa una vez en la consola
de Tailscale (DNS → MagicDNS y HTTPS Certificates).
"""
from __future__ import annotations

import ipaddress
import json
import shutil
import subprocess
import time
from pathlib import Path

CANDIDATOS = [
    r"C:\Program Files\Tailscale\tailscale.exe",
    r"C:\Program Files (x86)\Tailscale\tailscale.exe",
]
RENOVAR_DIAS = 30   # los certificados de Tailscale duran 90 días
RED_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def buscar() -> str | None:
    encontrado = shutil.which("tailscale")
    if encontrado:
        return encontrado
    for c in CANDIDATOS:
        if Path(c).exists():
            return c
    return None


def _run(exe: str, *args: str, espera: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run([exe, *args], capture_output=True, text=True, timeout=espera,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def es_tailscale(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in RED_TAILSCALE
    except ValueError:
        return False


def leer_estado(texto: str) -> dict:
    """Interpreta `tailscale status --json`. `directos` = IPs de Tailscale de los equipos que hoy se
    conectan directo por una red privada (están en el Wi-Fi de la tienda)."""
    d = json.loads(texto or "{}")
    yo = d.get("Self") or {}
    nombre = str(yo.get("DNSName") or "").rstrip(".").lower()
    directos = set()
    for par in (d.get("Peer") or {}).values():
        host = str(par.get("CurAddr") or "").rsplit(":", 1)[0].strip("[]")
        try:
            privada = bool(host) and ipaddress.ip_address(host).is_private
        except ValueError:
            privada = False
        if privada:
            directos.update(ip for ip in (par.get("TailscaleIPs") or []) if "." in ip)
    return {
        "conectado": d.get("BackendState") == "Running",
        "estado": str(d.get("BackendState") or ""),   # Running, Stopped (apagado), NeedsLogin, Starting…
        "nombre": nombre,
        "ips": [ip for ip in (yo.get("TailscaleIPs") or []) if "." in ip],
        "https_activo": bool(nombre) and nombre in [str(x).rstrip(".").lower() for x in (d.get("CertDomains") or [])],
        "directos": sorted(directos),
    }


def asegurar_cert(exe: str, carpeta: Path, nombre: str, ahora: float | None = None) -> tuple[Path, Path]:
    """Pide (o renueva) el certificado de Tailscale para `nombre`. Lanza RuntimeError si no se puede."""
    carpeta.mkdir(parents=True, exist_ok=True)
    crt, key = carpeta / "tailscale.crt", carpeta / "tailscale.key"
    info = carpeta / "tailscale.json"
    previo = json.loads(info.read_text()) if info.exists() else {}
    ahora = time.time() if ahora is None else ahora
    if (crt.exists() and key.exists() and previo.get("nombre") == nombre
            and ahora - crt.stat().st_mtime < RENOVAR_DIAS * 86400):
        return crt, key
    r = _run(exe, "cert", "--cert-file", str(crt), "--key-file", str(key), nombre, espera=90)
    if r.returncode != 0 or not crt.exists():
        raise RuntimeError((r.stderr or r.stdout or "tailscale cert falló").strip().splitlines()[-1][:300])
    info.write_text(json.dumps({"nombre": nombre}))
    return crt, key


def consultar(carpeta_certs: Path, con_cert: bool = True) -> dict:
    """Estado completo para el panel del PC y el servidor."""
    exe = buscar()
    vacio = {"instalado": False, "conectado": False, "estado": "", "nombre": "", "ips": [], "https_activo": False,
             "directos": [], "cert": None, "error": ""}
    if not exe:
        return vacio
    try:
        est = leer_estado(_run(exe, "status", "--json").stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as e:
        return {**vacio, "instalado": True, "error": f"No se pudo leer Tailscale: {e}"}
    est.update(instalado=True, cert=None, error="")
    if con_cert and est["conectado"] and est["nombre"] and est["https_activo"]:
        try:
            est["cert"] = asegurar_cert(exe, carpeta_certs, est["nombre"])
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            est["error"] = f"Tailscale no entregó el certificado: {e}"
    return est
