"""Proceso de visión de una cámara: lee fotogramas, detecta y reconoce, y publica en el PLC.

Un proceso por cámara:   python3 vision.py <nombre_de_la_cámara>

Variables de entorno:
  PLC_URL       por defecto http://127.0.0.1:8080
  PLC_TOKEN     o el archivo .token (el mismo de la web)
  PLC_MODELOS   carpeta de modelos (por defecto modelos/)
  PLC_ROSTROS   archivo de embeddings (por defecto rostros.json)

Si la cámara no da fotogramas, el proceso publica todas sus entradas en falso y
reintenta con espera creciente (1, 2, 4... hasta 30 s). Al recibir SIGTERM apaga
sus entradas antes de salir.
"""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

import requests

from fuente_video import FuenteCaida, FuenteVideo, ocultar_credenciales
from registro import UMBRAL_COSENO, AlmacenRostros, identificar
from vigilancia import VigilanteCamara

RECARGA_CONFIG_S = 30.0
LATIDO_S = 1.0
TOPE_ESPERA_S = 30.0
BASE = Path(__file__).resolve().parent
log = logging.getLogger("vision")


def siguiente_espera(intento):
    """1, 2, 4, 8, 16 y luego 30 s como tope."""
    return min(TOPE_ESPERA_S, 2.0 ** intento)


class Vision:
    """Una cámara. Todas sus dependencias llegan por parámetro para poder probarla con dobles."""

    def __init__(self, nombre, config, personas, rostros, abrir_fuente, detector,
                 reconocedor, publicar, reloj):
        self.nombre = nombre
        self.config = config
        self.personas = list(personas)
        self.rostros = rostros
        self._abrir = abrir_fuente
        self._detector = detector
        self._reconocedor = reconocedor
        self._publicar = publicar
        self._reloj = reloj
        self._fuente = None
        self._intento = 0
        self._proximo_intento = 0.0
        self._proxima_deteccion = 0.0
        self._ultima_publicacion = None
        self._vigilante = VigilanteCamara(nombre, config["detectar"], config["reconocer"], self.personas)
        self._valores = {n: False for n in self._vigilante.etiquetas()}

    def ciclo(self):
        """Una vuelta: abrir si hace falta, leer, analizar y publicar lo que toque."""
        ahora = self._reloj()
        if self._fuente is None:
            if ahora < self._proximo_intento:
                self._latido(ahora)
                return
            try:
                self._fuente = self._abrir(self.config["fuente"])
                self._intento = 0
                log.info("cámara %s abierta (%s)", self.nombre, ocultar_credenciales(self.config["fuente"]))
            except FuenteCaida as exc:
                self._sin_senal(ahora, exc)
                return
        try:
            imagen = self._fuente.leer()
        except FuenteCaida as exc:
            self._fuente.cerrar()
            self._fuente = None
            self._sin_senal(ahora, exc)
            return
        if ahora >= self._proxima_deteccion:
            self._proxima_deteccion = ahora + 1.0 / self.config["fps"]
            detectados, identidades = self._analizar(imagen)
            self._valores = self._vigilante.procesar(detectados, identidades)
            self._enviar(ahora)
        else:
            self._latido(ahora)

    def apagar(self):
        """Antes de salir: todas las entradas de la cámara a falso."""
        self._valores = {n: False for n in self._valores}
        self._publicar(self._valores)
        if self._fuente is not None:
            self._fuente.cerrar()
            self._fuente = None

    def _sin_senal(self, ahora, exc):
        espera = siguiente_espera(self._intento)
        self._intento += 1
        self._proximo_intento = ahora + espera
        self._valores = {n: False for n in self._valores}
        log.warning("cámara %s sin señal (%s); reintento en %.0f s",
                    self.nombre, ocultar_credenciales(str(exc)), espera)
        self._enviar(ahora)

    def _analizar(self, imagen):
        detectados = set(self._detector.detectar(imagen))
        identidades = set()
        if self._reconocedor is not None and self.config["reconocer"]:
            for embedding in self._reconocedor.embeddings(imagen):
                slug = identificar(embedding, self.rostros, UMBRAL_COSENO)
                identidades.add(slug or "desconocido")
            if identidades:
                detectados.add("persona")  # un rostro también cuenta como persona
        return detectados, identidades

    def _latido(self, ahora):
        if self._ultima_publicacion is None or ahora - self._ultima_publicacion >= LATIDO_S:
            self._enviar(ahora)

    def _enviar(self, ahora):
        self._publicar(dict(self._valores))
        self._ultima_publicacion = ahora


def leer_config(sesion, base_url, token, nombre):
    """(config de la cámara, slugs de personas) según el programa actual, o None si no existe."""
    r = sesion.get(f"{base_url}/api/programa", headers={"X-PLC-Token": token}, timeout=5)
    r.raise_for_status()
    programa = r.json()["programa"]
    camara = programa.get("camaras", {}).get(nombre)
    if camara is None:
        return None
    return camara, list(programa.get("personas", {}))


def _token():
    token = os.environ.get("PLC_TOKEN", "").strip()
    if token:
        return token
    return (BASE / ".token").read_text(encoding="utf-8").strip()


def main(argv):
    if len(argv) != 2:
        print("Uso: python3 vision.py <nombre_de_la_cámara>", file=sys.stderr)
        return 2
    nombre = argv[1]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    base_url = os.environ.get("PLC_URL", "http://127.0.0.1:8080")
    token = _token()
    modelos = Path(os.environ.get("PLC_MODELOS", BASE / "modelos"))
    rostros = AlmacenRostros(os.environ.get("PLC_ROSTROS", BASE / "rostros.json"))
    sesion = requests.Session()

    def publicar(valores):
        try:
            r = sesion.post(f"{base_url}/api/vision", json={"camara": nombre, "valores": valores},
                            headers={"X-PLC-Token": token}, timeout=3)
            r.raise_for_status()
        except requests.RequestException as exc:
            log.warning("no se pudo publicar en el PLC: %s", exc)

    # Espera a que la cámara exista en el programa (el PLC puede estar arrancando)
    intento = 0
    while True:
        try:
            cfg = leer_config(sesion, base_url, token, nombre)
            break
        except requests.RequestException as exc:
            log.warning("PLC no responde (%s); reintento", exc)
            time.sleep(siguiente_espera(intento))
            intento += 1
    if cfg is None:
        log.error("la cámara '%s' no existe en el programa", nombre)
        return 1
    camara, personas = cfg

    from vision_modelos import DetectorObjetos, Reconocedor
    detector = DetectorObjetos(str(modelos / "yolov8n.onnx"))
    reconocedor = None
    if camara["reconocer"]:
        reconocedor = Reconocedor(str(modelos / "face_detection_yunet_2023mar.onnx"),
                                  str(modelos / "face_recognition_sface_2021dec.onnx"))

    v = Vision(nombre, camara, personas, rostros.cargar(), FuenteVideo.abrir, detector,
               reconocedor, publicar, time.monotonic)
    parar = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: parar.set())
    proxima_recarga = time.monotonic() + RECARGA_CONFIG_S
    try:
        while not parar.is_set():
            if time.monotonic() >= proxima_recarga:
                proxima_recarga = time.monotonic() + RECARGA_CONFIG_S
                try:
                    nueva = leer_config(sesion, base_url, token, nombre)
                except requests.RequestException:
                    nueva = (camara, personas)  # sin PLC seguimos con la última configuración
                if nueva is None:
                    log.error("la cámara '%s' se quitó del programa; el proceso termina", nombre)
                    break
                if nueva[0] != camara:
                    log.info("configuración de %s cambió; reinicie el proceso para aplicarla", nombre)
            v.ciclo()
            parar.wait(0.02)
    except KeyboardInterrupt:
        pass
    finally:
        v.apagar()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
