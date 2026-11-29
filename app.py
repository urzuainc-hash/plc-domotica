"""Servidor web del PLC: editor de programa, estado en vivo y mandos manuales.

Ejecutar en la Raspberry:  python3 app.py   ->  http://<ip-de-la-raspberry>:8080

Variables de entorno (opcionales):
  PLC_IO=gpio|sim     hardware real o simulación (por defecto: gpio si hay gpiozero)
  PLC_TOKEN=...       contraseña de la web (si no existe, se genera en el archivo .token)
  PLC_PROGRAMA=ruta   archivo del programa (por defecto programa.json)
  PLC_PUERTO=8080
"""
from __future__ import annotations

import atexit
import json
import os
import secrets
import shutil
import signal
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from engine import PLC, ErrorPrograma, validar
from hal import crear_hardware
from registro import MAX_FOTOS, MIN_FOTOS, AlmacenRostros, decodificar_imagen, enrolar

BASE = Path(__file__).resolve().parent
ARCHIVO = Path(os.environ.get("PLC_PROGRAMA", BASE / "programa.json"))
ANTERIOR = ARCHIVO.parent / (ARCHIVO.stem + ".anterior.json")
EJEMPLO = BASE / "programa_ejemplo.json"
PUERTO = int(os.environ.get("PLC_PUERTO", "8080"))

app = Flask(__name__)
plc = None
TOKEN = ""
ROSTROS = AlmacenRostros(os.environ.get("PLC_ROSTROS", BASE / "rostros.json"))
RECONOCEDOR = None  # se crea la primera vez que se inscribe a alguien (OpenCV pesa)


def cargar_token():
    token = os.environ.get("PLC_TOKEN", "").strip()
    if token:
        return token
    archivo = BASE / ".token"
    if archivo.exists():
        return archivo.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(18)
    archivo.write_text(token, encoding="utf-8")
    try:
        archivo.chmod(0o600)
    except OSError:
        pass
    print(f"[PLC] Token nuevo guardado en {archivo}: {token}")
    return token


def leer_json(ruta):
    return json.loads(ruta.read_text(encoding="utf-8"))


def aplicar(prog):
    """Valida, carga en caliente y guarda. La versión anterior queda como respaldo."""
    errores = validar(prog)
    if errores:
        raise ErrorPrograma(errores)
    plc.cargar(prog)
    if ARCHIVO.exists():
        shutil.copyfile(ARCHIVO, ANTERIOR)
    tmp = ARCHIVO.parent / (ARCHIVO.name + ".tmp")
    tmp.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, ARCHIVO)


def responder_aplicacion(prog, mensaje):
    try:
        aplicar(prog)
    except ErrorPrograma as exc:
        return error("El programa tiene errores; no se aplicó nada", 422, exc.errores)
    except Exception as exc:  # p. ej. un pin ya ocupado por otro proceso
        return error(f"No se pudo configurar el hardware o guardar: {exc}", 500)
    return jsonify(ok=True, mensaje=mensaje)


def error(mensaje, codigo=400, errores=None):
    return jsonify(ok=False, error=mensaje, errores=errores or []), codigo


def ejecutar(fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        return error(str(exc))
    except RuntimeError as exc:
        return error(str(exc), 409)
    return jsonify(ok=True)


@app.before_request
def exigir_token():
    if request.path.startswith("/api/"):
        recibido = request.headers.get("X-PLC-Token", "")
        if not secrets.compare_digest(recibido.encode(), TOKEN.encode()):
            return jsonify(ok=False, error="Token incorrecto o ausente"), 401


@app.get("/")
def inicio():
    return render_template("index.html")


@app.get("/api/estado")
def estado():
    return jsonify(plc.estado())


@app.get("/api/programa")
def programa_actual():
    return jsonify(ok=True, programa=plc.programa())


@app.post("/api/programa/validar")
def validar_programa():
    prog = request.get_json(silent=True)
    if not isinstance(prog, dict):
        return error("El cuerpo debe ser un objeto JSON")
    errores = validar(prog)
    return jsonify(ok=not errores, errores=errores)


@app.post("/api/programa")
def aplicar_programa():
    prog = request.get_json(silent=True)
    if not isinstance(prog, dict):
        return error("El cuerpo debe ser un objeto JSON")
    return responder_aplicacion(prog, "Programa aplicado en caliente y guardado")


@app.post("/api/programa/restaurar")
def restaurar():
    if not ANTERIOR.exists():
        return error("No hay una versión anterior guardada", 404)
    return responder_aplicacion(leer_json(ANTERIOR), "Se restauró la versión anterior")


@app.post("/api/forzar")
def forzar():
    datos = request.get_json(silent=True) or {}
    return ejecutar(plc.forzar, str(datos.get("nombre", "")), str(datos.get("modo", "")))


@app.post("/api/secuencia")
def secuencia():
    datos = request.get_json(silent=True) or {}
    return ejecutar(plc.secuencia, str(datos.get("nombre", "")), str(datos.get("accion", "")))


@app.post("/api/valor")
def valor():
    datos = request.get_json(silent=True) or {}
    try:
        numero = float(datos.get("valor"))
    except (TypeError, ValueError):
        return error("El valor debe ser un número")
    return ejecutar(plc.escribir_valor, str(datos.get("nombre", "")), numero)


@app.post("/api/entrada")
def entrada():
    datos = request.get_json(silent=True) or {}
    return ejecutar(plc.simular_entrada, str(datos.get("nombre", "")), bool(datos.get("valor")))


@app.post("/api/fallas/reset")
def reset_fallas():
    plc.reset_fallas()
    return jsonify(ok=True)


@app.post("/api/vision")
def vision():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return error("El cuerpo debe ser un objeto JSON")
    return ejecutar(plc.actualizar_vision, str(datos.get("camara", "")), datos.get("valores"))


def obtener_reconocedor():
    global RECONOCEDOR
    if RECONOCEDOR is None:
        from vision_modelos import Reconocedor  # import perezoso: la web arranca sin OpenCV

        modelos = Path(os.environ.get("PLC_MODELOS", BASE / "modelos"))
        RECONOCEDOR = Reconocedor(str(modelos / "face_detection_yunet_2023mar.onnx"),
                                  str(modelos / "face_recognition_sface_2021dec.onnx"))
    return RECONOCEDOR


@app.post("/api/personas")
def crear_persona():
    datos = request.get_json(silent=True) or {}
    slug = str(datos.get("slug", "")).strip()
    nombre = str(datos.get("nombre", "")).strip()
    prog = plc.programa()
    if slug in prog.get("personas", {}):
        return error(f"ya existe la persona '{slug}'", 409)
    prog.setdefault("personas", {})[slug] = nombre
    return responder_aplicacion(prog, f"Persona '{slug}' creada; ahora inscriba sus fotos")


@app.post("/api/personas/<slug>/fotos")
def inscribir_fotos(slug):
    if slug not in plc.programa().get("personas", {}):
        return error(f"no existe la persona '{slug}'", 404)
    archivos = request.files.getlist("fotos")
    if not MIN_FOTOS <= len(archivos) <= MAX_FOTOS:
        return error(f"se piden entre {MIN_FOTOS} y {MAX_FOTOS} fotos (recibidas {len(archivos)})", 422)
    try:
        reconocedor = obtener_reconocedor()
    except Exception as exc:
        return error(f"Modelos de rostros no disponibles en modelos/: {exc}", 503)
    try:
        embedding = enrolar([decodificar_imagen(a.read()) for a in archivos], reconocedor)
    except ValueError as exc:
        return error(str(exc), 422)
    ROSTROS.guardar(slug, embedding)  # las fotos ya no existen: solo queda el embedding
    return jsonify(ok=True, muestras=len(archivos))


@app.delete("/api/personas/<slug>")
def borrar_persona(slug):
    prog = plc.programa()
    if slug not in prog.get("personas", {}):
        return error(f"no existe la persona '{slug}'", 404)
    del prog["personas"][slug]
    try:
        aplicar(prog)
    except ErrorPrograma as exc:
        return error("No se puede borrar: una regla o secuencia usa a esta persona", 422, exc.errores)
    except Exception as exc:
        return error(f"No se pudo configurar el hardware o guardar: {exc}", 500)
    ROSTROS.borrar(slug)  # solo después de que el programa quedó bien
    return jsonify(ok=True, mensaje=f"Persona '{slug}' borrada")


def iniciar():
    global plc, TOKEN
    TOKEN = cargar_token()
    if not ARCHIVO.exists():
        shutil.copyfile(EJEMPLO, ARCHIVO)
    plc = PLC(crear_hardware)
    plc.cargar(leer_json(ARCHIVO))
    plc.arrancar()
    atexit.register(plc.cerrar)


if __name__ == "__main__":
    iniciar()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # apaga salidas al parar el servicio
    print(f"[PLC] Editor en http://0.0.0.0:{PUERTO}")
    app.run(host="0.0.0.0", port=PUERTO, debug=False, threaded=True, use_reloader=False)
