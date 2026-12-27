"""Una sola app abierta por PC.

Si se abre dos veces, la segunda tomaría otro puerto y los celulares seguirían hablando con la primera
(o con ninguna, si la primera se cierra). Por eso la segunda no arranca: trae al frente la ventana que ya
estaba y se cierra. Si la primera se está cerrando (por ejemplo, durante una actualización), se espera.
"""
from __future__ import annotations

import ctypes
import json
import sys
import time
import urllib.request

NOMBRE = "Local\\SCMoviltec-Inventario"
ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0, WAIT_ABANDONED = 0x0, 0x80


def ya_abierto(puerto: int = 8765, espera: float = 2) -> bool:
    """¿Hay un SCMoviltec atendiendo en este PC, en ese puerto?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/v1/hola", timeout=espera) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == "scmoviltec"
    except Exception:  # noqa: BLE001 — cualquier falla = no hay otra
        return False


class Candado:
    """Mutex con nombre de Windows. `tomar()` devuelve True si esta es la única app abierta."""

    def __init__(self, nombre: str = NOMBRE):
        self.nombre = nombre
        self.handle = None

    def tomar(self, espera: float = 0) -> bool:
        if sys.platform != "win32":
            return True
        k = ctypes.windll.kernel32
        k.CreateMutexW.restype = ctypes.c_void_p
        self.handle = k.CreateMutexW(None, False, self.nombre)
        if not self.handle:
            return True   # Windows no lo dio: mejor abrir que quedarse sin app
        r = k.WaitForSingleObject(ctypes.c_void_p(self.handle), int(espera * 1000))
        return r in (WAIT_OBJECT_0, WAIT_ABANDONED)   # ABANDONED = la otra se cerró sin soltarlo

    def soltar(self):
        if self.handle and sys.platform == "win32":
            k = ctypes.windll.kernel32
            k.ReleaseMutex(ctypes.c_void_p(self.handle))
            k.CloseHandle(ctypes.c_void_p(self.handle))
        self.handle = None


def traer_al_frente(titulo: str) -> bool:
    if sys.platform != "win32":
        return False
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    hwnd = u.FindWindowW(None, titulo)
    if not hwnd:
        return False
    u.ShowWindow(ctypes.c_void_p(hwnd), 9)   # SW_RESTORE (por si estaba minimizada)
    u.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True


def avisar(titulo: str, texto: str):
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, texto, titulo, 0x40 | 0x40000)   # icono de información, encima
    else:
        print(texto)


def asegurar_unica(titulo: str, puerto: int = 8765, espera_cierre: float = 30) -> Candado | None:
    """Devuelve el candado si esta app puede abrir; None si ya hay otra abierta (y la trae al frente)."""
    c = Candado()
    if c.tomar(espera=3):
        return c
    # otra la tiene: si está atendiendo, es una app abierta de verdad
    if ya_abierto(puerto):
        if not traer_al_frente(titulo):
            avisar(titulo, "SC Móvil Tec ya está abierto en este PC.\n\nUsa esa ventana: no hace falta abrirlo dos veces.")
        return None
    # no atiende: se está cerrando (o actualizando). Se espera a que termine.
    inicio = time.monotonic()
    while time.monotonic() - inicio < espera_cierre:
        if c.tomar(espera=1):
            return c
        if ya_abierto(puerto, espera=1):
            traer_al_frente(titulo)
            return None
    avisar(titulo, "Otra ventana de SC Móvil Tec no termina de cerrarse.\n\nCiérrala (o reinicia el PC) y vuelve a abrir.")
    return None
