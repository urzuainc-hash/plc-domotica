"""Fuentes de vídeo para la visión: USB (OpenCV), CSI (picamera2) y RTSP (OpenCV + FFmpeg).

cv2 y picamera2 se importan dentro de las funciones: importar este módulo es barato
y las pruebas de parseo corren sin cámara ni librerías de visión.

Formato de la fuente:  usb:N   csi:N   rtsp://usuario:clave@host/ruta
"""
from __future__ import annotations

import os
import re

from engine import FUENTE_RE

# RTSP por TCP (menos cuadros perdidos en Wi-Fi) y 5 s de espera al conectar.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")


class FuenteCaida(RuntimeError):
    """La cámara no se pudo abrir o dejó de entregar fotogramas."""


def parsear_fuente(texto):
    """'usb:0' -> ('usb', 0); 'csi:1' -> ('csi', 1); 'rtsp://...' -> ('rtsp', url)."""
    if not isinstance(texto, str) or not FUENTE_RE.match(texto):
        raise ValueError(f"fuente inválida {texto!r}")
    if texto.startswith("rtsp://"):
        return "rtsp", texto
    tipo, _, indice = texto.partition(":")
    return tipo, int(indice)


def ocultar_credenciales(texto):
    """Para logs: 'rtsp://u:p@host/ruta' -> 'rtsp://***@host/ruta'."""
    return re.sub(r"//[^/@\s]+@", "//***@", texto)


def _abrir_cv(valor):
    import cv2

    if isinstance(valor, int):
        captura = cv2.VideoCapture(valor)
    else:
        captura = cv2.VideoCapture(valor, cv2.CAP_FFMPEG)
    captura.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # siempre el cuadro más reciente
    if not captura.isOpened():
        captura.release()
        raise FuenteCaida(f"no se pudo abrir {ocultar_credenciales(str(valor))}")
    return captura


def _abrir_csi(indice):
    try:
        from picamera2 import Picamera2
    except ImportError as exc:
        raise FuenteCaida("picamera2 no está instalado (apt install python3-picamera2)") from exc
    try:
        camara = Picamera2(indice)
        # picamera2 'RGB888' entrega BGR en memoria, que es el orden que usa OpenCV.
        camara.configure(camara.create_video_configuration(main={"format": "RGB888", "size": (640, 480)}))
        camara.start()
    except Exception as exc:
        raise FuenteCaida(f"no se pudo abrir la cámara CSI {indice}: {exc}") from exc
    return camara


class FuenteVideo:
    def __init__(self, captura, tipo):
        self._captura = captura
        self.tipo = tipo

    @classmethod
    def abrir(cls, texto):
        tipo, valor = parsear_fuente(texto)
        if tipo == "csi":
            return cls(_abrir_csi(valor), "csi")
        return cls(_abrir_cv(valor), tipo)

    def leer(self):
        """Devuelve un fotograma BGR (numpy). Lanza FuenteCaida si no hay fotograma."""
        if self.tipo == "csi":
            try:
                return self._captura.capture_array()
            except Exception as exc:
                raise FuenteCaida(f"la cámara CSI dejó de responder: {exc}") from exc
        ok, cuadro = self._captura.read()
        if not ok or cuadro is None:
            raise FuenteCaida(f"la fuente {self.tipo} dejó de entregar fotogramas")
        return cuadro

    def cerrar(self):
        if self.tipo == "csi":
            self._captura.stop()
            self._captura.close()
        else:
            self._captura.release()
