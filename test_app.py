"""Pruebas de la API web (Flask test client, E/S simuladas).
Ejecutar:  python3 -m unittest -v test_app
"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

BASE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp())
os.environ.update(PLC_IO="sim", PLC_TOKEN="prueba-123", PLC_PROGRAMA=str(TMP / "programa.json"))
sys.path.insert(0, str(BASE))
import app as servidor  # noqa: E402
from engine import PLC  # noqa: E402
from hal import crear_hardware  # noqa: E402
from registro import AlmacenRostros  # noqa: E402

H = {"X-PLC-Token": "prueba-123"}
NOMBRE_EJEMPLO = json.loads((BASE / "programa_ejemplo.json").read_text(encoding="utf-8"))["nombre"]


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        servidor.iniciar()
        cls.c = servidor.app.test_client()

    @classmethod
    def tearDownClass(cls):
        servidor.plc.cerrar()

    def test_pagina_y_token(self):
        self.assertEqual(self.c.get("/").status_code, 200)
        self.assertEqual(self.c.get("/api/estado").status_code, 401)
        r = self.c.get("/api/estado", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["simulacion"])

    def test_programa_invalido_no_se_aplica(self):
        r = self.c.post("/api/programa", headers=H, json={"entradas": []})
        self.assertEqual(r.status_code, 422)
        self.assertTrue(r.get_json()["errores"])

    def test_aplicar_guardar_y_restaurar(self):
        prog = json.loads((BASE / "programa_ejemplo.json").read_text(encoding="utf-8"))
        prog["nombre"] = "Prueba web"
        r = self.c.post("/api/programa", headers=H, json=prog)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.c.get("/api/estado", headers=H).get_json()["programa"], "Prueba web")
        self.assertTrue((TMP / "programa.json").exists())
        self.assertEqual(self.c.post("/api/programa/restaurar", headers=H).status_code, 200)
        self.assertEqual(self.c.get("/api/estado", headers=H).get_json()["programa"], NOMBRE_EJEMPLO)

    def test_mandos_manuales(self):
        r = self.c.post("/api/forzar", headers=H, json={"nombre": "luz_pasillo", "modo": "on"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.c.get("/api/estado", headers=H).get_json()["forzados"]["luz_pasillo"])
        self.c.post("/api/forzar", headers=H, json={"nombre": "luz_pasillo", "modo": "auto"})
        self.assertEqual(
            self.c.post("/api/forzar", headers=H, json={"nombre": "no_existe", "modo": "on"}).status_code, 400)

        r = self.c.post("/api/valor", headers=H, json={"nombre": "temp_sala", "valor": "23.5"})
        self.assertEqual(r.status_code, 200)
        self.assertAlmostEqual(self.c.get("/api/estado", headers=H).get_json()["valores"]["temp_sala"], 23.5)

        self.assertEqual(
            self.c.post("/api/entrada", headers=H, json={"nombre": "pir_pasillo", "valor": True}).status_code, 200)
        self.assertEqual(
            self.c.post("/api/secuencia", headers=H, json={"nombre": "Buenas noches", "accion": "iniciar"}).status_code,
            200)
        self.assertEqual(
            self.c.post("/api/secuencia", headers=H, json={"nombre": "Buenas noches", "accion": "detener"}).status_code,
            200)
        self.assertEqual(self.c.post("/api/fallas/reset", headers=H).status_code, 200)


def programa_con_camara():
    p = json.loads((BASE / "programa_ejemplo.json").read_text(encoding="utf-8"))
    p["camaras"] = {"puerta": {"fuente": "usb:0", "detectar": ["persona", "perro"]},
                    "patio": {"fuente": "usb:1", "detectar": ["persona"]}}
    return p


class VisionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # PLC propio con cámaras, sin tocar el de ApiTests
        servidor.TOKEN = "prueba-123"
        servidor.plc = PLC(crear_hardware)
        servidor.plc.cargar(programa_con_camara())
        cls.c = servidor.app.test_client()

    @classmethod
    def tearDownClass(cls):
        servidor.plc.cerrar()

    def test_vision_requiere_token(self):
        r = self.c.post("/api/vision", json={"camara": "puerta", "valores": {}})
        self.assertEqual(r.status_code, 401)

    def test_vision_publica_y_estado_lo_muestra(self):
        r = self.c.post("/api/vision", headers=H,
                        json={"camara": "puerta", "valores": {"puerta_persona": True}})
        self.assertEqual(r.status_code, 200)
        servidor.plc.scan()  # el scan es quien aplica los valores publicados
        e = self.c.get("/api/estado", headers=H).get_json()
        self.assertTrue(e["virtuales"]["puerta_persona"])
        self.assertTrue(e["vision"]["puerta"]["activa"])

    def test_vision_camara_desconocida_400(self):
        r = self.c.post("/api/vision", headers=H, json={"camara": "cocina", "valores": {}})
        self.assertEqual(r.status_code, 400)

    def test_vision_rechaza_tag_ajeno_y_valor_no_bool(self):
        r = self.c.post("/api/vision", headers=H,
                        json={"camara": "patio", "valores": {"puerta_persona": True}})
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/vision", headers=H,
                        json={"camara": "puerta", "valores": {"puerta_persona": "si"}})
        self.assertEqual(r.status_code, 400)

    def test_vision_cuerpo_no_objeto_400(self):
        r = self.c.post("/api/vision", headers=H, json=[1, 2])
        self.assertEqual(r.status_code, 400)


class FakeReconocedorApp:
    """Doble del reconocedor: una imagen negra no tiene rostro; las demás tienen uno."""

    def embeddings(self, imagen):
        if imagen.max() == 0:
            return []
        return [unit([1.0, 0.0])]


def unit(v):
    v = np.array(v, dtype=float)
    return v / np.linalg.norm(v)


def png(valor):
    ok, buf = cv2.imencode(".png", np.full((8, 8, 3), valor, np.uint8))
    return buf.tobytes()


def programa_con_personas():
    p = programa_con_camara()
    p["camaras"]["puerta"]["reconocer"] = True
    p["personas"] = {"juan": "Juan"}
    p["reglas"].append({"bobina": "luz_pasillo", "si": "puerta_juan"})
    return p


class PersonasApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._previo = (servidor.ARCHIVO, servidor.ANTERIOR, servidor.RECONOCEDOR,
                        servidor.ROSTROS, servidor.plc, servidor.TOKEN)
        servidor.ARCHIVO = self.tmp / "programa.json"
        servidor.ANTERIOR = self.tmp / "programa.anterior.json"
        servidor.RECONOCEDOR = FakeReconocedorApp()
        servidor.ROSTROS = AlmacenRostros(self.tmp / "rostros.json")
        servidor.TOKEN = "prueba-123"
        servidor.plc = PLC(crear_hardware)
        servidor.plc.cargar(programa_con_personas())
        self.c = servidor.app.test_client()

    def tearDown(self):
        servidor.plc.cerrar()
        (servidor.ARCHIVO, servidor.ANTERIOR, servidor.RECONOCEDOR,
         servidor.ROSTROS, servidor.plc, servidor.TOKEN) = self._previo

    def subir_fotos(self, persona, fotos):
        archivos = [(io.BytesIO(f), f"foto{i}.png") for i, f in enumerate(fotos)]
        return self.c.post(f"/api/personas/{persona}/fotos", headers=H, data={"fotos": archivos})

    def test_pagina_tiene_tarjetas_de_visión_y_personas(self):
        html = self.c.get("/").get_data(as_text=True)
        for ident in ['id="personas"', 'id="vision"', 'id="virtuales"', 'id="btn-crear-persona"']:
            self.assertIn(ident, html)

    def test_crear_persona(self):
        r = self.c.post("/api/personas", headers=H, json={"slug": "ana", "nombre": "Ana"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(servidor.plc.programa()["personas"]["ana"], "Ana")

    def test_crear_persona_duplicada_409(self):
        r = self.c.post("/api/personas", headers=H, json={"slug": "juan", "nombre": "Juan"})
        self.assertEqual(r.status_code, 409)

    def test_crear_persona_con_slug_invalido_422(self):
        r = self.c.post("/api/personas", headers=H, json={"slug": "Ana Ruiz", "nombre": "Ana"})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("Ana Ruiz", servidor.plc.programa()["personas"])

    def test_fotos_con_una_sin_rostro_422_y_no_guarda(self):
        r = self.subir_fotos("juan", [png(255), png(255), png(0), png(255), png(255)])
        self.assertEqual(r.status_code, 422)
        self.assertIn("foto 3: sin rostro", r.get_data(as_text=True))
        self.assertNotIn("juan", servidor.ROSTROS.cargar())

    def test_fotos_validas_guardan_embedding(self):
        r = self.subir_fotos("juan", [png(255)] * 5)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["muestras"], 5)
        self.assertIn("juan", servidor.ROSTROS.cargar())

    def test_fotos_de_persona_inexistente_404(self):
        self.assertEqual(self.subir_fotos("ana", [png(255)] * 5).status_code, 404)

    def test_fotos_sin_modelos_503(self):
        servidor.RECONOCEDOR = None
        with mock.patch.dict(os.environ, {"PLC_MODELOS": str(self.tmp / "sin_modelos")}):
            r = self.subir_fotos("juan", [png(255)] * 5)
        self.assertEqual(r.status_code, 503)

    def test_borrar_persona_en_uso_422(self):
        servidor.ROSTROS.guardar("juan", unit([1.0, 0.0]))
        r = self.c.delete("/api/personas/juan", headers=H)
        self.assertEqual(r.status_code, 422)
        self.assertIn("juan", servidor.plc.programa()["personas"])
        self.assertIn("juan", servidor.ROSTROS.cargar())

    def test_borrar_persona_libre_quita_embedding(self):
        self.c.post("/api/personas", headers=H, json={"slug": "ana", "nombre": "Ana"})
        servidor.ROSTROS.guardar("ana", unit([0.0, 1.0]))
        r = self.c.delete("/api/personas/ana", headers=H)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertNotIn("ana", servidor.plc.programa()["personas"])
        self.assertNotIn("ana", servidor.ROSTROS.cargar())


if __name__ == "__main__":
    unittest.main()
