"""Registro de personas: embeddings de rostros, coincidencia e inscripción.

Solo se guardan embeddings (vectores de 128 o 512 números), nunca fotos.
Las fotos de inscripción se decodifican en memoria y se descartan.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

UMBRAL_COSENO = 0.363  # recomendado para SFace con coseno; calibrar con fotos reales
MIN_FOTOS, MAX_FOTOS = 5, 10


def _unitario(v):
    v = np.asarray(v, dtype=float).ravel()
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


def identificar(embedding, rostros, umbral=UMBRAL_COSENO):
    """Slug de la persona cuyo rostro se parece más, o None si ninguno supera el umbral."""
    if not rostros:
        return None
    e = _unitario(embedding)
    mejor, puntaje = None, -np.inf
    for slug, referencia in rostros.items():
        s = float(e @ _unitario(referencia))
        if s > puntaje:
            mejor, puntaje = slug, s
    return mejor if puntaje >= umbral else None


def promediar(embeddings):
    """Promedio de vectores normalizados, vuelto a normalizar."""
    return _unitario(np.mean([_unitario(e) for e in embeddings], axis=0))


def enrolar(imagenes, reconocedor):
    """Embedding de una persona a partir de 5 a 10 fotos con exactamente un rostro cada una.

    Si alguna foto no sirve, se rechaza toda la inscripción y el error lista cada problema.
    """
    if not MIN_FOTOS <= len(imagenes) <= MAX_FOTOS:
        raise ValueError(f"se piden entre {MIN_FOTOS} y {MAX_FOTOS} fotos (recibidas {len(imagenes)})")
    embeddings, problemas = [], []
    for i, imagen in enumerate(imagenes, 1):
        caras = reconocedor.embeddings(imagen)
        if not caras:
            problemas.append(f"foto {i}: sin rostro")
        elif len(caras) > 1:
            problemas.append(f"foto {i}: varios rostros")
        else:
            embeddings.append(caras[0])
    if problemas:
        raise ValueError("; ".join(problemas))
    return promediar(embeddings)


def decodificar_imagen(datos: bytes):
    """Bytes de JPEG o PNG -> imagen BGR (numpy). Lanza ValueError si no es imagen."""
    import cv2

    imagen = cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_COLOR)
    if imagen is None:
        raise ValueError("un archivo no es una imagen JPEG o PNG válida")
    return imagen


class AlmacenRostros:
    """Embeddings por persona en un JSON. Escritura atómica; el archivo queda con permisos 600."""

    def __init__(self, ruta):
        self._ruta = Path(ruta)

    def cargar(self):
        if not self._ruta.exists():
            return {}
        datos = json.loads(self._ruta.read_text(encoding="utf-8"))
        return {slug: np.asarray(v, dtype=np.float32) for slug, v in datos.items()}

    def _escribir(self, datos):
        tmp = self._ruta.with_name(self._ruta.name + ".tmp")
        tmp.write_text(json.dumps({s: [float(x) for x in v] for s, v in datos.items()}), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self._ruta)

    def guardar(self, slug, embedding):
        datos = self.cargar()
        datos[slug] = np.asarray(embedding, dtype=np.float32)
        self._escribir(datos)

    def borrar(self, slug):
        datos = self.cargar()
        if slug not in datos:
            return False
        del datos[slug]
        self._escribir(datos)
        return True
