"""Capa de hardware: GPIO de la Raspberry (gpiozero) o simulación en PC.

Convenciones:
- Entrada lógica = 1 cuando el dispositivo está activo (con pull-up, el contacto va a GND).
  'invertida' la invierte.
- Salida lógica = 1 activa la salida. Con 'activa_baja' (módulos de relés típicos)
  el pin físico va a LOW para encender la carga.
- Al arrancar y al cerrar, todas las salidas quedan en estado físico APAGADO.
"""
from __future__ import annotations

import os


def gpiozero_disponible():
    try:
        import gpiozero  # noqa: F401
        return True
    except Exception:
        return False


class HardwareSim:
    """Simulación para probar en PC. Las entradas se cambian desde la web."""

    def __init__(self, programa):
        self._entradas = {n: False for n in programa.get("entradas", {})}
        self._salidas = {n: False for n in [*programa.get("salidas", {}), *programa.get("motores", {})]}

    def leer(self):
        return dict(self._entradas)

    def escribir(self, valores):
        self._salidas.update({n: bool(v) for n, v in valores.items()})

    def set_entrada(self, nombre, valor):
        self._entradas[nombre] = bool(valor)

    def salidas(self):
        return dict(self._salidas)

    def cerrar(self):
        self._salidas = {n: False for n in self._salidas}


class HardwareGpio:
    def __init__(self, programa):
        # Raspberry Pi 5 no soporta RPi.GPIO: gpiozero necesita el backend lgpio.
        os.environ.setdefault("GPIOZERO_PIN_FACTORY", "lgpio")
        from gpiozero import DigitalInputDevice, DigitalOutputDevice

        self._entradas = {}
        self._inv_entradas = {}
        self._salidas = {}
        try:
            for n, c in programa.get("entradas", {}).items():
                self._entradas[n] = DigitalInputDevice(c["pin"], pull_up=c.get("pull", "up") == "up")
                self._inv_entradas[n] = bool(c.get("invertida", False))
            for n, c in {**programa.get("salidas", {}), **programa.get("motores", {})}.items():
                inv = bool(c.get("activa_baja", False))
                # Arranque seguro: el pin físico empieza en el estado "apagado"
                self._salidas[n] = (DigitalOutputDevice(c["pin"], initial_value=inv), inv)
        except Exception as exc:
            self.cerrar()
            raise RuntimeError(
                f"No se pudo configurar el GPIO: {exc}. En Raspberry Pi 5 instala lgpio "
                "(pip install lgpio dentro del venv) y revisa que ningún otro programa use el mismo pin."
            ) from exc

    def leer(self):
        return {n: bool(d.value) != self._inv_entradas[n] for n, d in self._entradas.items()}

    def escribir(self, valores):
        for n, v in valores.items():
            dispositivo, inv = self._salidas[n]
            dispositivo.value = bool(v) != inv

    def cerrar(self):
        for dispositivo, inv in self._salidas.values():
            try:
                dispositivo.value = inv  # apagado
                dispositivo.close()
            except Exception:
                pass
        for d in self._entradas.values():
            try:
                d.close()
            except Exception:
                pass
        self._salidas.clear()
        self._entradas.clear()


def crear_hardware(programa, modo=None):
    modo = (modo or os.environ.get("PLC_IO") or ("gpio" if gpiozero_disponible() else "sim")).lower()
    if modo == "gpio":
        return HardwareGpio(programa)
    if modo == "sim":
        return HardwareSim(programa)
    raise ValueError(f"PLC_IO desconocido: {modo!r} (use gpio o sim)")
