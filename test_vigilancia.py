"""Pruebas de la lógica de vigilancia (sin cámara ni modelos).
Ejecutar:  python3 -m unittest -v test_vigilancia
"""
import unittest

from vigilancia import Estabilizador, VigilanteCamara


class EstabilizadorTests(unittest.TestCase):
    def test_necesita_tres_lecturas_para_encender(self):
        e = Estabilizador(3)
        self.assertEqual([e.paso(True) for _ in range(3)], [False, False, True])

    def test_apaga_tras_tres_lecturas_falsas(self):
        e = Estabilizador(3)
        for _ in range(3):
            e.paso(True)
        self.assertEqual([e.paso(False), e.paso(False), e.paso(False)], [True, True, False])

    def test_lecturas_alternas_no_encienden(self):
        e = Estabilizador(3)
        self.assertEqual([e.paso(v) for v in [True, False, True, False, True, False]], [False] * 6)


class EtiquetasTests(unittest.TestCase):
    def test_solo_persona_sin_reconocer(self):
        v = VigilanteCamara("puerta", ["persona"], False, ["juan"])
        self.assertEqual(v.etiquetas(), ["puerta_persona"])

    def test_reconocer_agrega_desconocido_y_personas(self):
        v = VigilanteCamara("puerta", ["persona", "perro"], True, ["juan", "ana"])
        self.assertEqual(v.etiquetas(), ["puerta_persona", "puerta_perro", "puerta_desconocido",
                                         "puerta_juan", "puerta_ana"])


class ProcesarTests(unittest.TestCase):
    def test_clase_no_configurada_se_ignora(self):
        v = VigilanteCamara("p", ["persona"], False, [], confirmar=1)
        self.assertEqual(v.procesar({"perro"}, set()), {"p_persona": False})

    def test_identidad_enciende_solo_su_etiqueta(self):
        v = VigilanteCamara("puerta", ["persona"], True, ["juan", "ana"], confirmar=1)
        self.assertEqual(v.procesar({"persona"}, {"juan"}), {
            "puerta_persona": True, "puerta_desconocido": False,
            "puerta_juan": True, "puerta_ana": False})

    def test_desconocido_solo_con_reconocer(self):
        v = VigilanteCamara("p", ["persona"], False, ["juan"], confirmar=1)
        self.assertNotIn("p_desconocido", v.procesar({"persona"}, set()))

    def test_confirmacion_por_fotogramas(self):
        v = VigilanteCamara("puerta", ["persona"], False, [], confirmar=3)
        salidas = [v.procesar({"persona"}, set())["puerta_persona"] for _ in range(3)]
        self.assertEqual(salidas, [False, False, True])


if __name__ == "__main__":
    unittest.main()
