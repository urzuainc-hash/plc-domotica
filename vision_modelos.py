"""Modelos de visión: detección de personas y perros (YOLO ONNX) y rostros (YuNet + SFace).

Los modelos no se descargan desde el código. Van en modelos/ (o en PLC_MODELOS):
  yolov8n.onnx                          exportado con ultralytics en una PC
  face_detection_yunet_2023mar.onnx     detección de rostros
  face_recognition_sface_2021dec.onnx   embedding de rostros

cv2 se importa dentro de los métodos: decodificar_yolo funciona sin OpenCV.
"""
from __future__ import annotations

import numpy as np

# Índices COCO de las clases que nos interesan.
CLASES_YOLO = {0: "persona", 16: "perro"}
TAM_YOLO = 640


def decodificar_yolo(salida, umbral=0.5):
    """Clases presentes en una salida YOLOv8 (1, 84, N) o (84, N).

    Las filas 0-3 son la caja y las filas 4 en adelante son la puntuación de cada clase.
    Basta con que una ancla supere el umbral. No se hace NMS porque solo importa si
    la clase aparece, no cuántas veces.
    """
    s = np.asarray(salida)
    if s.ndim == 3:
        s = s[0]
    puntuaciones = s[4:]
    presentes = set()
    for indice, nombre in CLASES_YOLO.items():
        if indice < puntuaciones.shape[0] and float(puntuaciones[indice].max()) >= umbral:
            presentes.add(nombre)
    return presentes


class DetectorObjetos:
    def __init__(self, ruta_onnx, umbral=0.5):
        import cv2

        self._red = cv2.dnn.readNetFromONNX(ruta_onnx)
        self._umbral = umbral

    def detectar(self, imagen_bgr):
        import cv2

        blob = cv2.dnn.blobFromImage(imagen_bgr, 1 / 255.0, (TAM_YOLO, TAM_YOLO),
                                     swapRB=True, crop=False)
        self._red.setInput(blob)
        return decodificar_yolo(self._red.forward(), self._umbral)


class Reconocedor:
    """Un embedding por rostro detectado en la imagen (lista vacía si no hay rostros)."""

    def __init__(self, ruta_yunet, ruta_sface, puntuacion_minima=0.8):
        import cv2

        self._deteccion = cv2.FaceDetectorYN.create(ruta_yunet, "", (320, 320), puntuacion_minima, 0.3)
        self._sface = cv2.FaceRecognizerSF.create(ruta_sface, "")

    def embeddings(self, imagen_bgr):
        alto, ancho = imagen_bgr.shape[:2]
        self._deteccion.setInputSize((ancho, alto))
        _, caras = self._deteccion.detect(imagen_bgr)
        if caras is None:
            return []
        return [self._sface.feature(self._sface.alignCrop(imagen_bgr, cara)).flatten().astype(np.float32)
                for cara in caras]
