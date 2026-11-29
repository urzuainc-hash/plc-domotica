"""Pruebas del proceso de visión por cámara (dobles de cámara, detector y PLC; reloj simulado).
Ejecutar:  python3 -m unittest -v test_vision
"""
import unittest

import numpy as np

from fuente_video import FuenteCaida
from vision import Vision, siguiente_espera

CUADRO = np.zeros((4, 4, 3), np.uint8)


class FakeFuente:
    def __init__(self, cuadros):
        self.cuadros = list(cuadros)
        self.cerrada = False

    def leer(self):
        if not self.cuadros:
            raise FuenteCaida("sin fotogramas")
        return self.cuadros.pop(0)

    def cerrar(self):
        self.cerrada = True


class FakeDetector:
    def __init__(self, clases):
        self.clases = set(clases)

    def detectar(self, imagen):
        return set(self.clases)


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Publicaciones(list):
    def __call__(self, valores):
        self.append(dict(valores))


def config(**cambios):
    c = {"fuente": "usb:0", "fps": 10, "detectar": ["persona", "perro"], "reconocer": False}
    c.update(cambios)
    return c


def nueva(abrir, detector=None, cfg=None, publicar=None, reloj=None):
    return Vision("puerta", cfg or config(), [], {}, abrir, detector or FakeDetector([]),
                  None, publicar if publicar is not None else Publicaciones(),
                  reloj or Reloj())


class EsperaTests(unittest.TestCase):
    def test_espera_con_tope_de_30_segundos(self):
        self.assertEqual([siguiente_espera(i) for i in range(7)], [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0])


class CicloTests(unittest.TestCase):
    def test_camara_caida_publica_todo_en_falso(self):
        def abrir(_):
            raise FuenteCaida("no responde")
        pub = Publicaciones()
        v = nueva(abrir, publicar=pub)
        v.ciclo()
        self.assertEqual(pub[-1], {"puerta_persona": False, "puerta_perro": False})

    def test_reintenta_con_espera_creciente(self):
        intentos = []
        reloj = Reloj()

        def abrir(_):
            intentos.append(reloj.t)
            raise FuenteCaida("no responde")
        v = nueva(abrir, reloj=reloj)
        for t in [0.0, 1.0, 2.0, 3.0, 5.0, 7.0]:
            reloj.t = t
            v.ciclo()
        self.assertEqual(intentos, [0.0, 1.0, 3.0, 7.0])

    def test_publica_valores_del_vigilante(self):
        fuente = FakeFuente([CUADRO, CUADRO, CUADRO])
        reloj = Reloj()
        pub = Publicaciones()
        v = nueva(lambda _: fuente, FakeDetector({"persona"}), publicar=pub, reloj=reloj)
        for i in range(3):
            reloj.t = i * 0.2
            v.ciclo()
        self.assertTrue(pub[-1]["puerta_persona"])
        self.assertFalse(pub[-1]["puerta_perro"])

    def test_fallo_al_leer_cierra_la_fuente_y_publica_falso(self):
        fuente = FakeFuente([])  # leer() lanza FuenteCaida de inmediato
        pub = Publicaciones()
        v = nueva(lambda _: fuente, publicar=pub)
        v.ciclo()
        self.assertTrue(fuente.cerrada)
        self.assertFalse(any(pub[-1].values()))

    def test_latido_cada_segundo_mientras_no_hay_camara(self):
        def abrir(_):
            raise FuenteCaida("no responde")
        reloj = Reloj()
        pub = Publicaciones()
        v = nueva(abrir, publicar=pub, reloj=reloj)
        for t in [0.0, 0.5, 1.0]:
            reloj.t = t
            v.ciclo()
        self.assertEqual(len(pub), 2)  # t=0 y t=1; t=0.5 no llega al segundo

    def test_apagar_publica_falso_y_cierra(self):
        fuente = FakeFuente([CUADRO])
        pub = Publicaciones()
        v = nueva(lambda _: fuente, FakeDetector({"persona"}), publicar=pub)
        v.ciclo()
        v.apagar()
        self.assertTrue(fuente.cerrada)
        self.assertFalse(any(pub[-1].values()))

    def test_log_no_muestra_credenciales(self):
        def abrir(_):
            raise FuenteCaida("rtsp://u:p@192.168.1.50/stream1 no responde")
        v = nueva(abrir, cfg=config(fuente="rtsp://u:p@192.168.1.50/stream1"))
        with self.assertLogs(level="WARNING") as cm:
            v.ciclo()
        salida = "\n".join(cm.output)
        self.assertNotIn("u:p@", salida)
        self.assertIn("***@192.168.1.50", salida)


if __name__ == "__main__":
    unittest.main()
