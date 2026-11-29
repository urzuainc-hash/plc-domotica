"""Pruebas del registro de personas y rostros (sin modelos: se usa un doble).
Ejecutar:  python3 -m unittest -v test_registro
"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from registro import AlmacenRostros, decodificar_imagen, enrolar, identificar, promediar


def unit(v):
    v = np.array(v, dtype=float)
    return v / np.linalg.norm(v)


class FakeReconocedor:
    """Devuelve, en orden, la lista de embeddings que se le indique para cada foto."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)

    def embeddings(self, imagen):
        return self.respuestas.pop(0)


class IdentificarTests(unittest.TestCase):
    def test_coincidencia_sobre_umbral(self):
        v = unit([1.0, 0.0, 0.0])
        self.assertEqual(identificar(v + 0.01, {"juan": v}), "juan")

    def test_bajo_umbral_es_none(self):
        self.assertIsNone(identificar(unit([0.0, 1.0, 0.0]), {"juan": unit([1.0, 0.0, 0.0])}))

    def test_sin_rostros_registrados_es_none(self):
        self.assertIsNone(identificar(unit([1.0, 0.0, 0.0]), {}))

    def test_elige_el_mas_parecido(self):
        ana = unit([0.0, 1.0, 0.0])
        juan = unit([1.0, 0.0, 0.0])
        self.assertEqual(identificar(juan, {"ana": ana, "juan": juan}), "juan")


class PromediarTests(unittest.TestCase):
    def test_resultado_unitario(self):
        m = promediar([unit([1.0, 0.0]), unit([0.0, 1.0])])
        self.assertAlmostEqual(float(np.linalg.norm(m)), 1.0, places=6)


class EnrolarTests(unittest.TestCase):
    def fotos(self, n):
        return [np.zeros((4, 4, 3), np.uint8)] * n

    def test_exige_entre_5_y_10_fotos(self):
        with self.assertRaises(ValueError):
            enrolar(self.fotos(4), FakeReconocedor([[unit([1, 0])]] * 4))
        with self.assertRaises(ValueError):
            enrolar(self.fotos(11), FakeReconocedor([[unit([1, 0])]] * 11))

    def test_rechaza_sin_rostro_y_varios_rostros(self):
        r = FakeReconocedor([[unit([1, 0])], [], [unit([1, 0])], [unit([1, 0])], [unit([1, 0])]])
        with self.assertRaisesRegex(ValueError, "foto 2: sin rostro"):
            enrolar(self.fotos(5), r)
        r = FakeReconocedor([[unit([1, 0])], [unit([1, 0]), unit([0, 1])],
                             [unit([1, 0])], [unit([1, 0])], [unit([1, 0])]])
        with self.assertRaisesRegex(ValueError, "foto 2: varios rostros"):
            enrolar(self.fotos(5), r)

    def test_informa_todos_los_problemas(self):
        r = FakeReconocedor([[], [], [unit([1, 0])], [unit([1, 0])], [unit([1, 0])]])
        with self.assertRaises(ValueError) as cm:
            enrolar(self.fotos(5), r)
        self.assertIn("foto 1: sin rostro", str(cm.exception))
        self.assertIn("foto 2: sin rostro", str(cm.exception))

    def test_promedio_de_cinco_fotos_validas(self):
        r = FakeReconocedor([[unit([1, 0])]] * 5)
        self.assertTrue(np.allclose(enrolar(self.fotos(5), r), unit([1, 0])))


class DecodificarImagenTests(unittest.TestCase):
    def test_bytes_que_no_son_imagen(self):
        with self.assertRaises(ValueError):
            decodificar_imagen(b"esto no es una imagen")


class AlmacenRostrosTests(unittest.TestCase):
    def test_ida_y_vuelta_y_borrado(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = AlmacenRostros(str(Path(tmp) / "rostros.json"))
            self.assertEqual(a.cargar(), {})
            a.guardar("juan", unit([1, 0]))
            self.assertEqual(list(a.cargar()), ["juan"])
            self.assertTrue(np.allclose(a.cargar()["juan"], unit([1, 0])))
            self.assertTrue(a.borrar("juan"))
            self.assertFalse(a.borrar("juan"))


if __name__ == "__main__":
    unittest.main()
