"""Pruebas de las fuentes de vídeo (sin cámara real).
Ejecutar:  python3 -m unittest -v test_fuente_video
"""
import unittest

from fuente_video import FuenteCaida, FuenteVideo, ocultar_credenciales, parsear_fuente

try:
    import cv2  # noqa: F401
    HAY_CV2 = True
except ImportError:
    HAY_CV2 = False


class ParsearFuenteTests(unittest.TestCase):
    def test_usb_csi_y_rtsp(self):
        self.assertEqual(parsear_fuente("usb:0"), ("usb", 0))
        self.assertEqual(parsear_fuente("csi:1"), ("csi", 1))
        self.assertEqual(parsear_fuente("rtsp://u:p@192.168.1.50/stream1"),
                         ("rtsp", "rtsp://u:p@192.168.1.50/stream1"))

    def test_rechaza_fuentes_invalidas(self):
        for fuente in ["cam0", "usb:x", "rtsp://", "http://x"]:
            with self.subTest(fuente=fuente), self.assertRaises(ValueError):
                parsear_fuente(fuente)


class OcultarCredencialesTests(unittest.TestCase):
    def test_oculta_usuario_y_clave(self):
        self.assertEqual(ocultar_credenciales("rtsp://u:p@h/s"), "rtsp://***@h/s")

    def test_no_cambia_lo_que_no_tiene_credenciales(self):
        self.assertEqual(ocultar_credenciales("usb:0"), "usb:0")
        self.assertEqual(ocultar_credenciales("rtsp://192.168.1.50/stream1"),
                         "rtsp://192.168.1.50/stream1")


@unittest.skipUnless(HAY_CV2, "OpenCV no instalado")
class AbrirTests(unittest.TestCase):
    def test_usb_inexistente_lanza_fuente_caida(self):
        with self.assertRaises(FuenteCaida):
            FuenteVideo.abrir("usb:99")


if __name__ == "__main__":
    unittest.main()
