"""Pruebas del motor del PLC (sin hardware, con reloj simulado).
Ejecutar:  python3 -m unittest -v test_engine
"""
import copy
import json
import time
import unittest
from datetime import datetime
from pathlib import Path

from engine import PLC, ErrorPrograma, evaluar, nombres_virtuales, normalizar, validar
from hal import HardwareSim

EJEMPLO = json.loads((Path(__file__).parent / "programa_ejemplo.json").read_text(encoding="utf-8"))
PARED = datetime(2026, 11, 29, 12, 0)  # hora fija: no dispara secuencias por accidente


def nuevo_plc(prog=None):
    plc = PLC(HardwareSim)
    plc.cargar(copy.deepcopy(prog or EJEMPLO))
    return plc


def scan(plc, t, pared=PARED):
    plc.scan(ahora=t, pared=pared)


def salidas(plc):
    return plc.estado()["salidas"]


class ValidacionTests(unittest.TestCase):
    def prog(self):
        return copy.deepcopy(EJEMPLO)

    def test_ejemplo_es_valido(self):
        self.assertEqual(validar(EJEMPLO), [])

    def test_no_es_objeto(self):
        self.assertTrue(validar([]))

    def test_nombre_duplicado(self):
        p = self.prog()
        p["entradas"]["luz_sala"] = {"pin": 13}
        self.assertTrue(any("ya está definido" in e for e in validar(p)))

    def test_pin_repetido(self):
        p = self.prog()
        p["entradas"]["extra"] = {"pin": 17}
        self.assertTrue(any("pin 17" in e for e in validar(p)))

    def test_pin_invalido(self):
        p = self.prog()
        p["salidas"]["extra"] = {"pin": 1}
        self.assertTrue(any("pin BCM inválido" in e for e in validar(p)))

    def test_tag_desconocido(self):
        p = self.prog()
        p["reglas"][0]["si"] = "no_existe"
        self.assertTrue(any("tag desconocido 'no_existe'" in e for e in validar(p)))

    def test_bobina_debe_ser_salida(self):
        p = self.prog()
        p["reglas"][0]["bobina"] = "pir_pasillo"
        self.assertTrue(any("bobina" in e for e in validar(p)))

    def test_interbloqueo_inexistente(self):
        p = self.prog()
        p["motores"]["persiana_sube"]["interbloqueo"] = "fantasma"
        self.assertTrue(any("interbloqueo" in e for e in validar(p)))

    def test_repetir_sin_tiempos(self):
        p = self.prog()
        p["secuencias"][0]["repetir"] = True
        p["secuencias"][0]["pasos"] = [{"poner": {"luz_sala": True}}]
        self.assertTrue(any("repetir" in e for e in validar(p)))

    def test_pt_y_scan_invalidos(self):
        p = self.prog()
        p["bloques"]["t_pasillo"]["pt_s"] = 0
        p["scan_ms"] = 1
        errores = validar(p)
        self.assertTrue(any("pt_s" in e for e in errores))
        self.assertTrue(any("scan_ms" in e for e in errores))

    def test_cargar_invalido_conserva_programa(self):
        plc = nuevo_plc()
        malo = self.prog()
        malo["reglas"][0]["si"] = "nope"
        with self.assertRaises(ErrorPrograma):
            plc.cargar(malo)
        self.assertEqual(plc.programa()["nombre"], EJEMPLO["nombre"])


class LogicaTests(unittest.TestCase):
    def test_tof_mantiene_luz_pasillo(self):
        plc = nuevo_plc()
        plc.simular_entrada("pir_pasillo", True)
        scan(plc, 0)
        self.assertTrue(salidas(plc)["luz_pasillo"])
        plc.simular_entrada("pir_pasillo", False)
        scan(plc, 1)
        scan(plc, 100)
        self.assertTrue(salidas(plc)["luz_pasillo"])
        scan(plc, 125)
        self.assertFalse(salidas(plc)["luz_pasillo"])

    def test_boton_alterna_luz_sala(self):
        plc = nuevo_plc()

        def pulso(t, pulsado):
            plc.simular_entrada("boton_sala", pulsado)
            scan(plc, t)

        pulso(0, True)
        self.assertTrue(salidas(plc)["luz_sala"])
        pulso(1, True)   # mantener pulsado no alterna
        self.assertTrue(salidas(plc)["luz_sala"])
        pulso(2, False)
        self.assertTrue(salidas(plc)["luz_sala"])
        pulso(3, True)   # nuevo flanco: se apaga
        self.assertFalse(salidas(plc)["luz_sala"])

    def test_comparacion_ventilador(self):
        plc = nuevo_plc()
        plc.escribir_valor("temp_sala", 25)
        scan(plc, 0)
        self.assertFalse(salidas(plc)["ventilador"])
        plc.escribir_valor("temp_sala", 27)
        scan(plc, 1)
        self.assertTrue(salidas(plc)["ventilador"])

    def test_interbloqueo_apaga_ambos(self):
        plc = nuevo_plc()
        plc.simular_entrada("boton_subir", True)
        plc.simular_entrada("boton_bajar", True)
        scan(plc, 0)
        s = salidas(plc)
        self.assertFalse(s["persiana_sube"])
        self.assertFalse(s["persiana_baja"])
        self.assertTrue(any("Interbloqueo" in a for a in plc.estado()["alarmas"]))

    def test_tiempo_maximo_y_liberacion(self):
        plc = nuevo_plc()
        plc.simular_entrada("boton_subir", True)
        scan(plc, 0)
        self.assertTrue(salidas(plc)["persiana_sube"])
        scan(plc, 29)
        self.assertTrue(salidas(plc)["persiana_sube"])
        scan(plc, 31)
        self.assertFalse(salidas(plc)["persiana_sube"])
        self.assertIn("persiana_sube", plc.estado()["fallas"])
        plc.simular_entrada("boton_subir", False)
        scan(plc, 32)
        self.assertEqual(plc.estado()["fallas"], {})

    def test_forzar_y_liberar(self):
        plc = nuevo_plc()
        plc.forzar("luz_pasillo", "on")
        scan(plc, 0)
        self.assertTrue(salidas(plc)["luz_pasillo"])
        plc.forzar("luz_pasillo", "auto")
        scan(plc, 1)
        self.assertFalse(salidas(plc)["luz_pasillo"])

    def test_secuencia_buenas_noches(self):
        plc = nuevo_plc()
        plc.simular_entrada("boton_sala", True)
        scan(plc, 50)
        plc.simular_entrada("boton_sala", False)
        scan(plc, 51)
        self.assertTrue(salidas(plc)["luz_sala"])

        noche = datetime(2026, 11, 29, 23, 0)
        scan(plc, 100, pared=noche)
        self.assertTrue(plc.estado()["secuencias"]["Buenas noches"]["activa"])
        scan(plc, 103, pared=noche)   # paso 1 terminó (2 s): luces apagadas, baja la persiana
        s = salidas(plc)
        self.assertFalse(s["luz_sala"])
        self.assertTrue(s["persiana_baja"])

        plc.simular_entrada("fin_abajo", True)
        scan(plc, 104, pared=noche)   # paso 2 terminó por 'hasta'
        self.assertFalse(plc.estado()["secuencias"]["Buenas noches"]["activa"])
        scan(plc, 105, pared=noche)
        self.assertFalse(salidas(plc)["persiana_baja"])

    def test_secuencia_no_se_repite_el_mismo_minuto(self):
        plc = nuevo_plc()
        noche = datetime(2026, 11, 29, 23, 0)
        scan(plc, 100, pared=noche)
        scan(plc, 110, pared=noche)
        scan(plc, 300, pared=noche)  # ya terminó; mismo minuto: no debe volver a arrancar
        self.assertFalse(plc.estado()["secuencias"]["Buenas noches"]["activa"])

    def test_reemplazo_en_caliente(self):
        plc = nuevo_plc()
        scan(plc, 0)
        nuevo = copy.deepcopy(EJEMPLO)
        nuevo["nombre"] = "Otra casa"
        plc.cargar(nuevo)
        self.assertEqual(plc.programa()["nombre"], "Otra casa")
        self.assertEqual(plc.estado()["ciclos"], 0)

    def test_fallo_de_hardware_restaura_anterior(self):
        class Fabrica:
            def __init__(self):
                self.llamadas = 0

            def __call__(self, prog):
                self.llamadas += 1
                if self.llamadas == 2:
                    raise RuntimeError("pin ocupado")
                return HardwareSim(prog)

        plc = PLC(Fabrica())
        plc.cargar(EJEMPLO)
        nuevo = copy.deepcopy(EJEMPLO)
        nuevo["nombre"] = "Otra"
        with self.assertRaises(RuntimeError):
            plc.cargar(nuevo)
        self.assertEqual(plc.programa()["nombre"], EJEMPLO["nombre"])
        self.assertIsNotNone(plc.hw)

    def test_evaluar(self):
        env = {"a": True, "b": False, "t": 30.0}
        self.assertTrue(evaluar({"or": ["b", "a"]}, env))
        self.assertFalse(evaluar({"and": ["a", {"not": "a"}]}, env))
        self.assertTrue(evaluar({"cmp": ["t", ">=", 26]}, env))


def con_camara(**cambios):
    p = copy.deepcopy(EJEMPLO)
    p["camaras"] = {"puerta": {"fuente": "usb:0", "fps": 2,
                               "detectar": ["persona", "perro"], "reconocer": True}}
    p["personas"] = {"juan": "Juan"}
    p["camaras"]["puerta"].update(cambios)
    return p


class CamarasValidacionTests(unittest.TestCase):
    def test_camara_valida_sin_errores(self):
        self.assertEqual(validar(con_camara()), [])

    def test_fuente_invalida(self):
        for fuente in ["cam0", "usb:", "usb:x", "rtsp://", "http://x"]:
            with self.subTest(fuente=fuente):
                self.assertTrue(validar(con_camara(fuente=fuente)))

    def test_fuentes_validas(self):
        for fuente in ["usb:0", "csi:1", "rtsp://u:p@192.168.1.50/stream1"]:
            with self.subTest(fuente=fuente):
                self.assertEqual(validar(con_camara(fuente=fuente)), [])

    def test_nombre_camara_invalido(self):
        for nombre in ["Patio", "pa tio", "patió"]:
            with self.subTest(nombre=nombre):
                p = con_camara()
                p["camaras"][nombre] = p["camaras"].pop("puerta")
                self.assertTrue(validar(p))

    def test_detectar_y_fps_fuera_de_rango(self):
        self.assertTrue(validar(con_camara(detectar=["gato"])))
        self.assertTrue(validar(con_camara(detectar=[])))
        self.assertTrue(validar(con_camara(fps=0)))
        self.assertTrue(validar(con_camara(fps=11)))

    def test_colision_virtual_con_entrada(self):
        p = con_camara()
        p["entradas"]["puerta_persona"] = 4
        self.assertTrue(any("puerta_persona" in e for e in validar(p)))

    def test_regla_usa_persona_no_registrada(self):
        p = con_camara()
        p["reglas"].append({"bobina": "luz_pasillo", "si": "puerta_pedro"})
        self.assertTrue(validar(p))

    def test_virtual_de_persona_solo_existe_con_reconocer(self):
        p = con_camara(reconocer=False)
        p["reglas"].append({"bobina": "luz_pasillo", "si": "puerta_juan"})
        self.assertTrue(validar(p))

    def test_virtual_no_puede_ser_bobina(self):
        p = con_camara()
        p["reglas"].append({"bobina": "puerta_persona", "si": True})
        self.assertTrue(validar(p))

    def test_persona_con_slug_invalido(self):
        p = con_camara()
        p["personas"] = {"Juan Pérez": "Juan"}
        self.assertTrue(validar(p))

    def test_nombres_virtuales(self):
        p = con_camara()
        p["personas"] = {"juan": "Juan", "ana": "Ana"}
        self.assertEqual(nombres_virtuales(p), {
            "puerta_persona": "puerta", "puerta_perro": "puerta",
            "puerta_desconocido": "puerta", "puerta_juan": "puerta", "puerta_ana": "puerta"})

    def test_normalizar_defaults(self):
        p = normalizar({"camaras": {"puerta": {"fuente": "usb:0", "detectar": ["perro"]}}})
        self.assertEqual(p["camaras"]["puerta"]["fps"], 2)
        self.assertIs(p["camaras"]["puerta"]["reconocer"], False)
        self.assertEqual(p["personas"], {})


def con_regla_de_persona(prog=None):
    p = prog or con_camara()
    p["reglas"] = [{"bobina": "luz_pasillo", "si": "puerta_persona"}]
    return nuevo_plc(p)


class VisionTests(unittest.TestCase):
    def test_virtuales_empiezan_en_falso(self):
        plc = con_regla_de_persona()
        self.assertEqual(plc.virtuales["puerta_persona"], False)
        self.assertEqual(set(plc.virtuales), {"puerta_persona", "puerta_perro",
                                              "puerta_desconocido", "puerta_juan"})

    def test_watchdog_apaga_virtuales_sin_latido(self):
        plc = con_regla_de_persona()
        plc.actualizar_vision("puerta", {"puerta_persona": True}, ahora=100.0)
        scan(plc, 101.0)
        self.assertTrue(plc.virtuales["puerta_persona"])
        scan(plc, 106.0)  # 6 s sin latido (el límite es 5 s)
        self.assertFalse(plc.virtuales["puerta_persona"])

    def test_regla_con_virtual_enciende_y_apaga_salida(self):
        plc = con_regla_de_persona()
        plc.actualizar_vision("puerta", {"puerta_persona": True}, ahora=10.0)
        scan(plc, 10.5)
        self.assertTrue(salidas(plc)["luz_pasillo"])
        scan(plc, 16.0)
        self.assertFalse(salidas(plc)["luz_pasillo"])

    def test_vision_rechaza_tag_de_otra_camara(self):
        p = con_camara()
        p["camaras"]["patio"] = {"fuente": "usb:1", "detectar": ["persona"]}
        plc = nuevo_plc(p)
        with self.assertRaises(ValueError):
            plc.actualizar_vision("patio", {"puerta_persona": True})

    def test_vision_rechaza_camara_inexistente_y_valor_no_bool(self):
        plc = con_regla_de_persona()
        with self.assertRaises(ValueError):
            plc.actualizar_vision("cocina", {"cocina_persona": True})
        with self.assertRaises(ValueError):
            plc.actualizar_vision("puerta", {"puerta_persona": 1})

    def test_estado_muestra_vision(self):
        plc = con_regla_de_persona()
        self.assertFalse(plc.estado()["vision"]["puerta"]["activa"])
        plc.actualizar_vision("puerta", {"puerta_persona": True})
        scan(plc, time.monotonic())
        e = plc.estado()
        self.assertTrue(e["vision"]["puerta"]["activa"])
        self.assertLess(e["vision"]["puerta"]["hace_s"], 5.0)
        self.assertTrue(e["virtuales"]["puerta_persona"])
        self.assertEqual(e["personas"], {"juan": "Juan"})


if __name__ == "__main__":
    unittest.main()
