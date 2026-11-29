"""Pruebas de los modelos de visión. La decodificación se prueba con datos sintéticos;
las pruebas con modelos reales se omiten si los archivos no están en modelos/.
Ejecutar:  python3 -m unittest -v test_vision_modelos
"""
import os
import unittest
from pathlib import Path

import numpy as np

from vision_modelos import DetectorObjetos, Reconocedor, decodificar_yolo

DIR = Path(os.environ.get("PLC_MODELOS", Path(__file__).resolve().parent / "modelos"))


def salida_vacia():
    return np.zeros((1, 84, 8400), np.float32)


class DecodificarYoloTests(unittest.TestCase):
    def test_detecta_persona_y_perro(self):
        s = salida_vacia()
        s[0, 4 + 0, 10] = 0.9   # persona
        s[0, 4 + 16, 20] = 0.7  # perro
        self.assertEqual(decodificar_yolo(s, 0.5), {"persona", "perro"})

    def test_respeta_el_umbral(self):
        s = salida_vacia()
        s[0, 4 + 16, 20] = 0.4
        self.assertEqual(decodificar_yolo(s, 0.5), set())

    def test_ignora_otras_clases(self):
        s = salida_vacia()
        s[0, 4 + 2, 5] = 0.99  # coche
        self.assertEqual(decodificar_yolo(s, 0.5), set())

    def test_acepta_forma_sin_lote(self):
        s = salida_vacia()[0]
        s[4, 3] = 0.8
        self.assertEqual(decodificar_yolo(s, 0.5), {"persona"})

    def test_sin_objetos(self):
        self.assertEqual(decodificar_yolo(salida_vacia(), 0.5), set())


@unittest.skipUnless((DIR / "yolov8n.onnx").exists(), "modelo YOLO no instalado en modelos/")
class DetectorRealTests(unittest.TestCase):
    def test_imagen_negra_no_detecta_nada(self):
        det = DetectorObjetos(str(DIR / "yolov8n.onnx"))
        self.assertEqual(det.detectar(np.zeros((480, 640, 3), np.uint8)), set())


@unittest.skipUnless((DIR / "face_detection_yunet_2023mar.onnx").exists()
                     and (DIR / "face_recognition_sface_2021dec.onnx").exists(),
                     "modelos YuNet/SFace no instalados en modelos/")
class ReconocedorRealTests(unittest.TestCase):
    def test_imagen_negra_no_tiene_rostros(self):
        rec = Reconocedor(str(DIR / "face_detection_yunet_2023mar.onnx"),
                          str(DIR / "face_recognition_sface_2021dec.onnx"))
        self.assertEqual(rec.embeddings(np.zeros((480, 640, 3), np.uint8)), [])


if __name__ == "__main__":
    unittest.main()
