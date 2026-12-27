"""Que el PC no se duerma mientras la app atiende a los celulares.

- Enchufado: se le pide a Windows que no suspenda el equipo (SetThreadExecutionState) mientras la app
  esté abierta. La pantalla sí se puede apagar; lo que importa es que el servidor siga respondiendo.
- Con batería: se deja dormir normal (para no agotarla) y el panel lo avisa.
- Cerrar la tapa del portátil duerme el equipo aunque se pida lo anterior: eso solo se cambia en la
  configuración de energía de Windows (powercfg LIDACTION). El panel muestra cómo está y ofrece cambiarlo.
"""
from __future__ import annotations

import ctypes
import re
import subprocess
import sys
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
REVISAR_CADA = 60   # segundos: si lo desenchufan o lo enchufan, se ajusta solo

# GUID del ajuste «al cerrar la tapa» (SUB_BUTTONS / LIDACTION) y lo que significa cada valor
ACCIONES_TAPA = {0: "nada", 1: "dormir", 2: "hibernar", 3: "apagar"}


class _EstadoEnergia(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def _sin_ventana():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def corriente() -> dict:
    """{'enchufado': bool, 'bateria': % o None, 'tiene_bateria': bool}. Fuera de Windows: enchufado."""
    if sys.platform != "win32":
        return {"enchufado": True, "bateria": None, "tiene_bateria": False}
    e = _EstadoEnergia()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(e)):
        return {"enchufado": True, "bateria": None, "tiene_bateria": False}
    sin_bateria = bool(e.BatteryFlag & 128) or e.BatteryFlag == 255
    return {"enchufado": e.ACLineStatus != 0,   # 1 = enchufado, 255 = no se sabe (PC de escritorio)
            "bateria": None if sin_bateria or e.BatteryLifePercent > 100 else int(e.BatteryLifePercent),
            "tiene_bateria": not sin_bateria}


def leer_tapa(texto: str) -> dict:
    """Interpreta `powercfg /q SCHEME_CURRENT SUB_BUTTONS LIDACTION` (en inglés o en español).
    Los dos últimos valores 0x… son: enchufado (AC) y con batería (DC). Sin ellos, el equipo no tiene tapa."""
    valores = re.findall(r":\s*0x([0-9a-fA-F]{8})\s*$", texto or "", re.M)
    if len(valores) < 2:
        return {"hay_tapa": False, "enchufado": None, "bateria": None}
    ac, dc = (int(v, 16) for v in valores[-2:])
    return {"hay_tapa": True, "enchufado": ACCIONES_TAPA.get(ac, str(ac)), "bateria": ACCIONES_TAPA.get(dc, str(dc))}


def tapa() -> dict:
    if sys.platform != "win32":
        return {"hay_tapa": False, "enchufado": None, "bateria": None}
    try:
        r = subprocess.run(["powercfg", "/q", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION"],
                           capture_output=True, text=True, timeout=10, creationflags=_sin_ventana())
        return leer_tapa(r.stdout)
    except (OSError, subprocess.SubprocessError):
        return {"hay_tapa": False, "enchufado": None, "bateria": None}


def tapa_no_hace_nada() -> dict:
    """Enchufado y con la tapa cerrada: no hacer nada (el PC sigue atendiendo). Con batería no se cambia."""
    try:
        for args in (["/setacvalueindex", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", "0"],
                     ["/setactive", "SCHEME_CURRENT"]):
            r = subprocess.run(["powercfg", *args], capture_output=True, text=True, timeout=15, creationflags=_sin_ventana())
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout or "Windows no dejó cambiarlo").strip()[:200]}
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error": f"No se pudo cambiar: {e}"}
    t = tapa()
    return {"ok": t.get("enchufado") == "nada", "tapa": t,
            "error": "" if t.get("enchufado") == "nada" else "Windows no guardó el cambio"}


class Despierto:
    """Hilo que mantiene el PC despierto mientras esté enchufado (y la app abierta)."""

    def __init__(self, revisar_cada: float = REVISAR_CADA):
        self.revisar_cada = revisar_cada
        self.activo = False          # ¿se le está pidiendo a Windows que no duerma?
        self.estado = corriente()
        self._parar = threading.Event()
        self._hilo = None

    def _pedir(self, despierto: bool) -> bool:
        if sys.platform != "win32":
            return despierto
        banderas = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if despierto else 0)
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(banderas)) and despierto

    def _vuelta(self):
        # SetThreadExecutionState vale para el hilo que lo pide: por eso todo pasa en este mismo hilo
        while True:
            self.estado = corriente()
            quiere = self.estado["enchufado"]
            if quiere != self.activo:
                self.activo = self._pedir(quiere)
            if self._parar.wait(self.revisar_cada):
                break
        self._pedir(False)
        self.activo = False

    def iniciar(self):
        if not self._hilo:
            self._hilo = threading.Thread(target=self._vuelta, name="despierto", daemon=True)
            self._hilo.start()
        return self

    def detener(self):
        self._parar.set()
        if self._hilo:
            self._hilo.join(5)
            self._hilo = None
