# Visión por cámara Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permitir añadir cámaras (USB, CSI o RTSP) sin tocar código. Cada cámara publica entradas virtuales (persona, perro, desconocido y una por cada persona registrada) que el programa PLC usa en reglas, secuencias y temporizadores.

**Architecture:** Un proceso `vision.py` por cámara lee fotogramas, detecta personas y perros con YOLO (ONNX) y reconoce rostros con YuNet + SFace. Publica el estado de sus entradas virtuales con `POST /api/vision`. El PLC guarda esas entradas en memoria con un watchdog: si una cámara deja de publicar durante 5 s, sus entradas se apagan. La lógica de decisión (confirmación por fotogramas, etiquetas, coincidencia de rostros, reintentos) es pura y se prueba sin cámara ni modelos.

**Tech Stack:** Python 3.11 (Raspberry Pi OS), Flask (existente), numpy, opencv-python-headless (`cv2.dnn`, `cv2.FaceDetectorYN`, `cv2.FaceRecognizerSF`), requests, picamera2 (solo para CSI, instalado con apt), pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-camaras-design.md`

## Global Constraints

- Todo corre en la Raspberry Pi 5 y en v1 solo con CPU. Sin Hailo ni Frigate.
- El vídeo y los embeddings de rostros no salen de la red local. No hay nube.
- Solo se guardan embeddings de rostros. Las fotos de inscripción se procesan en memoria y nunca se escriben a disco.
- No se guardan fotos de personas desconocidas.
- La detección de perro es genérica ("perro"), no reconoce un perro específico.
- Inscripción de una persona: 5 a 10 fotos, cada una con exactamente un rostro.
- Umbral de coincidencia por coseno: 0.363. Hay que calibrarlo con fotos reales antes de confiar en él.
- Watchdog: si una cámara no publica durante 5 s, sus entradas virtuales pasan a falso.
- Reintento de cámara: esperas de 1, 2, 4, 8, 16 y luego 30 s como tope.
- Todas las rutas `/api/*` exigen `X-PLC-Token` (ya existente).
- `/api/estado` nunca incluye la fuente de la cámara. Los logs muestran la fuente sin credenciales.
- Nombres de cámara y de persona: `^[a-z][a-z0-9_]{0,30}$`, sin acentos ni espacios. El nombre visible de la persona sí puede llevar acentos.
- Nombres virtuales: `<cam>_persona`, `<cam>_perro`, `<cam>_desconocido`, `<cam>_<slug>`.
- Limitación conocida: una persona se identifica solo cuando se ve su rostro. Si está de espaldas o lejos, cuenta como `persona` pero no como identificada.
- Los pasos de commit solo se ejecutan si Luis confirma que quiere repositorio git. Hoy el proyecto no es repo.

## Review Focus

1. Cámara desconectada o RTSP caído: el PLC sigue funcionando, las entradas virtuales de esa cámara quedan en falso y el proceso reintenta con espera creciente hasta 30 s. Prueba: Task 8 `test_camara_caida_publica_todo_en_falso` y `test_espera_tope_30_segundos`.
2. Proceso de visión muerto o colgado: las entradas virtuales se apagan a los 5 s y ninguna luz ni motor queda activado por una detección vieja. Prueba: Task 2 `test_watchdog_apaga_virtuales_sin_latido`.
3. Foto sin rostro o con varios rostros al inscribir: la petición responde 422 con el motivo y no guarda nada. Prueba: Task 7 `test_enrolar_rechaza_sin_rostro_o_varios` y `test_endpoint_fotos_422_sin_guardar`.
4. Borrar una persona que usa una regla: responde 422, el programa y el embedding quedan intactos. Prueba: Task 7 `test_borrar_persona_en_uso_422`.
5. Nombre o fuente inválidos (`cam0`, `rtsp://` sin host, slug con acento o espacio, nombre virtual que choca con una entrada): se rechaza el programa y el anterior sigue activo. Prueba: Task 1 `test_fuente_invalida`, `test_nombre_camara_invalido` y `test_colision_virtual_con_entrada`.

## File Structure

- Modify `engine.py`: esquema de `camaras` y `personas`, `nombres_virtuales`, `actualizar_vision`, watchdog, claves nuevas en `estado()`.
- Modify `app.py`: `POST /api/vision`, `POST /api/personas`, `POST /api/personas/<slug>/fotos`, `DELETE /api/personas/<slug>`.
- Create `fuente_video.py`: `parsear_fuente`, `ocultar_credenciales`, `FuenteCaida`, `FuenteVideo` (USB, CSI, RTSP).
- Create `vigilancia.py`: `Estabilizador` y `VigilanteCamara`. Sin dependencias de cv2.
- Create `vision_modelos.py`: `decodificar_yolo` (numpy puro), `DetectorObjetos`, `Reconocedor`.
- Create `registro.py`: `identificar`, `promediar`, `enrolar`, `decodificar_imagen`, `AlmacenRostros`.
- Create `vision.py`: proceso por cámara (CLI). Recibe sus dependencias por parámetro para poder probarlo con dobles.
- Create `deploy/plc-vision@.service`.
- Modify `templates/index.html`, `README.md`, `requirements.txt`. Create `.gitignore`.
- Tests en la raíz, con el mismo estilo que `test_engine.py`: `test_vigilancia.py`, `test_fuente_video.py`, `test_vision_modelos.py`, `test_registro.py`, `test_vision.py`. Se amplían `test_engine.py` y `test_app.py`.

---

### Task 0: Preparación del proyecto

**Files:**
- Create: `.gitignore`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: nada.
- Produces: `requirements.txt` con `opencv-python-headless>=4.9`, `numpy>=1.26`, `requests>=2.31`, y `pytest` en requisitos de desarrollo.

- [ ] **Step 1: Preguntar a Luis si quiere repositorio git.** Si dice que sí, `git init`. Si no, se omiten todos los pasos de commit del plan.

- [ ] **Step 2: Crear `.gitignore`** con: `.token`, `.env`, `programa.json`, `programa.anterior.json`, `rostros.json`, `modelos/`, `__pycache__/`, `*.pyc`, `.venv/`.

- [ ] **Step 3: Añadir las dependencias a `requirements.txt`.**

- [ ] **Step 4: Verificar la línea base.** Run: `python -m pytest -q`. Expected: todas las pruebas existentes pasan.

- [ ] **Step 5: Commit** (solo si hay repo): `git add .gitignore requirements.txt && git commit -m "chore: preparar proyecto para visión"` con las líneas de atribución del sistema.

---

### Task 1: Esquema de `camaras` y `personas`

**Files:**
- Modify: `engine.py` (`DEFAULTS`, `validar`, `normalizar`, nueva función `nombres_virtuales`)
- Test: `test_engine.py`

**Interfaces:**
- Consumes: `NOMBRE_RE` existente.
- Produces: `FUENTE_RE = re.compile(r"^(usb:\d{1,2}|csi:\d{1,2}|rtsp://[^\s/]+\S*)$")`; `nombres_virtuales(prog: dict) -> dict[str, str]` que devuelve nombre virtual → cámara dueña. `validar` y `normalizar` cubren `camaras` y `personas`. Ambas claves quedan en `DEFAULTS` como `{}`.

Reglas de validación:
- Cámara: nombre con `NOMBRE_RE`; `fuente` con `FUENTE_RE`; `fps` entero de 1 a 10 (default 2); `detectar` lista no vacía sin repetidos, con valores de `("persona", "perro")`; `reconocer` booleano (default `false`).
- Persona: slug con `NOMBRE_RE`; nombre visible, texto no vacío de 40 caracteres como máximo.
- Nombres virtuales: `<cam>_persona` si `persona` está en `detectar`; `<cam>_perro` si `perro` está; si `reconocer` es verdadero, `<cam>_desconocido` y `<cam>_<slug>` por cada persona.
- Ningún nombre virtual puede chocar con entradas, salidas, motores, marcas, valores o bloques, ni con otro nombre virtual.
- Las reglas, secuencias y bloques que usen un nombre virtual que no existe siguen dando el error de etiqueta desconocida. Para que eso funcione, el conjunto de nombres conocidos incluye los virtuales.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def base_con_camara(**cambios):
    p = copy.deepcopy(cargar_ejemplo())  # programa_ejemplo.json, como en test_engine.py
    p["camaras"] = {"puerta": {"fuente": "usb:0", "fps": 2,
                               "detectar": ["persona", "perro"], "reconocer": True}}
    p["personas"] = {"juan": "Juan"}
    p["camaras"]["puerta"].update(cambios)
    return p

def test_camara_valida_sin_errores():
    assert validar(base_con_camara()) == []

def test_fuente_invalida():
    for f in ["cam0", "usb:", "usb:x", "rtsp://", "http://x"]:
        assert validar(base_con_camara(fuente=f)), f

def test_nombre_camara_invalido():
    p = base_con_camara()
    for nombre in ["Patio", "pa tio", "patió"]:
        p2 = copy.deepcopy(p)
        p2["camaras"][nombre] = p2["camaras"].pop("puerta")
        assert validar(p2), nombre

def test_detectar_y_fps_fuera_de_rango():
    assert validar(base_con_camara(detectar=["gato"]))
    assert validar(base_con_camara(detectar=[]))
    assert validar(base_con_camara(fps=0))
    assert validar(base_con_camara(fps=11))

def test_colision_virtual_con_entrada():
    p = base_con_camara()
    p["entradas"]["puerta_persona"] = 4  # pin libre, pero el nombre choca
    assert any("puerta_persona" in e for e in validar(p))

def test_regla_usa_persona_no_registrada():
    p = base_con_camara()
    p["reglas"].append({"bobina": "luz_pasillo", "tipo": "salida", "si": "puerta_pedro"})
    assert validar(p)

def test_virtual_de_persona_solo_existe_con_reconocer():
    p = base_con_camara(reconocer=False)
    p["reglas"].append({"bobina": "luz_pasillo", "tipo": "salida", "si": "puerta_juan"})
    assert validar(p)

def test_normalizar_defaults():
    p = normalizar({"camaras": {"puerta": {"fuente": "usb:0", "detectar": ["perro"]}}})
    assert p["camaras"]["puerta"]["fps"] == 2
    assert p["camaras"]["puerta"]["reconocer"] is False
    assert p["personas"] == {}
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_engine.py -q -k "camara or virtual or fuente or colision or normalizar"`. Expected: FAIL.

- [ ] **Step 3: Implementar** `FUENTE_RE`, `nombres_virtuales`, las reglas de `validar` y los defaults de `normalizar`. El cambio se limita a `engine.py`.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest -q`. Expected: todas pasan.

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 2: Entradas virtuales, latido y watchdog

**Files:**
- Modify: `engine.py` (estado `virtuales` y `vision_ts`, método `actualizar_vision`, `scan`, `estado`)
- Test: `test_engine.py`

**Interfaces:**
- Consumes: `nombres_virtuales` (Task 1).
- Produces:
  - `VISION_TIMEOUT_S = 5.0`
  - `PLC.actualizar_vision(camara: str, valores: dict[str, bool], ahora: float | None = None) -> None`. Lanza `ValueError` si la cámara no existe, si una clave no pertenece a esa cámara o si un valor no es booleano.
  - `PLC.virtuales: dict[str, bool]`, con todos los nombres virtuales.
  - `estado()` añade `"virtuales"` y `"vision"`, donde `vision[cam] = {"activa": bool, "hace_s": float | None}`.

Comportamiento: en cada `scan`, para cada cámara, si nunca publicó o `ahora - vision_ts[cam] > VISION_TIMEOUT_S`, todas sus entradas virtuales valen falso. Si no, valen lo último publicado. Las entradas virtuales se mezclan en `env` antes de evaluar reglas. `ahora` es el mismo reloj monótono que usan los temporizadores. Si una cámara desaparece en una recarga en caliente, sus valores se descartan.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def test_watchdog_apaga_virtuales_sin_latido(plc_con_camara):
    plc = plc_con_camara  # cámara "puerta" con virtual puerta_persona, patrón de test_engine.py
    plc.actualizar_vision("puerta", {"puerta_persona": True}, ahora=100.0)
    plc.scan(ahora=101.0)
    assert plc.virtuales["puerta_persona"] is True
    plc.scan(ahora=106.0)  # 6 s sin latido
    assert plc.virtuales["puerta_persona"] is False

def test_regla_con_virtual_enciende_y_apaga_salida(plc_con_camara):
    # regla: luz_pasillo <- puerta_persona
    plc_con_camara.actualizar_vision("puerta", {"puerta_persona": True}, ahora=10.0)
    plc_con_camara.scan(ahora=10.5)
    assert plc_con_camara.estado()["salidas"]["luz_pasillo"] is True
    plc_con_camara.scan(ahora=16.0)
    assert plc_con_camara.estado()["salidas"]["luz_pasillo"] is False

def test_vision_rechaza_tag_de_otra_camara(plc_dos_camaras):
    with pytest.raises(ValueError):
        plc_dos_camaras.actualizar_vision("patio", {"puerta_persona": True})

def test_vision_rechaza_camara_inexistente_y_valor_no_bool(plc_con_camara):
    with pytest.raises(ValueError):
        plc_con_camara.actualizar_vision("cocina", {"cocina_persona": True})
    with pytest.raises(ValueError):
        plc_con_camara.actualizar_vision("puerta", {"puerta_persona": 1})

def test_estado_muestra_vision(plc_con_camara):
    plc_con_camara.actualizar_vision("puerta", {"puerta_persona": True}, ahora=50.0)
    plc_con_camara.scan(ahora=51.0)
    v = plc_con_camara.estado()["vision"]["puerta"]
    assert v["activa"] is True and v["hace_s"] == pytest.approx(1.0)
    assert plc_con_camara.estado()["virtuales"]["puerta_persona"] is True
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_engine.py -q -k "vision or watchdog or virtual"`. Expected: FAIL.

- [ ] **Step 3: Implementar** en `engine.py`. Los fixtures `plc_con_camara` y `plc_dos_camaras` usan el simulador de hardware del archivo.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest -q`. Expected: todas pasan.

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 3: API `POST /api/vision`

**Files:**
- Modify: `app.py`
- Test: `test_app.py`

**Interfaces:**
- Consumes: `PLC.actualizar_vision` (Task 2).
- Produces: `POST /api/vision` con cuerpo `{"camara": str, "valores": {str: bool}}`. Responde 200 `{"ok": true}`, 400 si el cuerpo o los valores no son válidos, y 401 sin token.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def test_vision_requiere_token(client):
    r = client.post("/api/vision", json={"camara": "puerta", "valores": {}})
    assert r.status_code == 401

def test_vision_publica_y_estado_lo_muestra(client_con_camara, token):
    r = client_con_camara.post("/api/vision", json={"camara": "puerta", "valores": {"puerta_persona": True}},
                               headers={"X-PLC-Token": token})
    assert r.status_code == 200
    e = client_con_camara.get("/api/estado", headers={"X-PLC-Token": token}).get_json()
    assert e["virtuales"]["puerta_persona"] is True

def test_vision_camara_desconocida_400(client_con_camara, token):
    r = client_con_camara.post("/api/vision", json={"camara": "cocina", "valores": {}},
                               headers={"X-PLC-Token": token})
    assert r.status_code == 400
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_app.py -q -k vision`. Expected: FAIL.

- [ ] **Step 3: Implementar** la ruta con `ejecutar(plc.actualizar_vision, camara, valores)`. Validar antes que el cuerpo sea un objeto JSON.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest -q`. Expected: todas pasan.

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 4: Fuentes de vídeo (`fuente_video.py`)

**Files:**
- Create: `fuente_video.py`
- Test: `test_fuente_video.py`

**Interfaces:**
- Consumes: `FUENTE_RE` de `engine.py` (Task 1).
- Produces:
  - `parsear_fuente(texto: str) -> tuple[str, int | str]`. Devuelve `("usb", 0)`, `("csi", 1)` o `("rtsp", "rtsp://...")`. Lanza `ValueError` si la fuente no es válida.
  - `ocultar_credenciales(texto: str) -> str`. Cambia `rtsp://usuario:clave@host` por `rtsp://***@host`.
  - `class FuenteCaida(RuntimeError)`.
  - `class FuenteVideo`: `abrir(texto: str) -> FuenteVideo` (classmethod, lanza `FuenteCaida` si no se puede abrir), `leer() -> np.ndarray` en BGR (lanza `FuenteCaida` si no hay fotograma), `cerrar() -> None`.

Detalles de implementación: `cv2` y `picamera2` se importan dentro de las funciones, para que importar el módulo sea barato. RTSP usa `OPENCV_FFMPEG_CAPTURE_OPTIONS="rtsp_transport;tcp|timeout;5000000"`, puesto con `os.environ.setdefault` al cargar el módulo. El búfer de captura se fija en 1. CSI usa `Picamera2(indice)` con configuración `RGB888` a 640x480.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def test_parsear_usb_csi_rtsp():
    assert parsear_fuente("usb:0") == ("usb", 0)
    assert parsear_fuente("csi:1") == ("csi", 1)
    assert parsear_fuente("rtsp://u:p@192.168.1.50/stream1") == ("rtsp", "rtsp://u:p@192.168.1.50/stream1")

def test_parsear_rechaza_fuentes_invalidas():
    for f in ["cam0", "usb:x", "rtsp://", "http://x"]:
        with pytest.raises(ValueError):
            parsear_fuente(f)

def test_ocultar_credenciales():
    assert ocultar_credenciales("rtsp://u:p@h/s") == "rtsp://***@h/s"
    assert ocultar_credenciales("usb:0") == "usb:0"

def test_abrir_usb_inexistente_lanza_fuentecaida():
    with pytest.raises(FuenteCaida):
        FuenteVideo.abrir("usb:99")  # se omite si cv2 no está instalado
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_fuente_video.py -q`. Expected: FAIL (no existe el módulo).

- [ ] **Step 3: Implementar** `fuente_video.py` con las funciones y clases de la sección Interfaces. Regex de credenciales: `re.sub(r"//[^/@]+@", "//***@", texto)`.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest test_fuente_video.py -q`. Expected: PASS (o SKIP en la prueba de cv2).

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 5: Lógica de vigilancia (`vigilancia.py`)

**Files:**
- Create: `vigilancia.py`
- Test: `test_vigilancia.py`

**Interfaces:**
- Consumes: nada (sin cv2).
- Produces:
  - `class Estabilizador`: `__init__(self, confirmar: int = 3)`, `paso(self, valor: bool) -> bool`. Cambia de estado solo después de `confirmar` lecturas seguidas iguales al nuevo valor. Empieza en falso.
  - `class VigilanteCamara`: `__init__(self, nombre: str, detectar: list[str], reconocer: bool, personas: list[str], confirmar: int = 3)`, `etiquetas(self) -> list[str]`, `procesar(self, detectados: set[str], identidades: set[str]) -> dict[str, bool]`.
    - `detectados` ⊆ `{"persona", "perro"}`. `identidades` ⊆ `{"desconocido"}` ∪ slugs.
    - Devuelve exactamente las claves de `etiquetas()`, cada una estabilizada.
    - Una clase no configurada se ignora sin error.

Orden de `etiquetas()`: primero `_persona` y `_perro` según `detectar`; después, si `reconocer`, `_desconocido` y luego `_<slug>` en el orden de `personas`.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def test_estabilizador_necesita_tres_lecturas():
    e = Estabilizador(3)
    assert [e.paso(True) for _ in range(3)] == [False, False, True]

def test_estabilizador_apaga_tras_tres_falsas():
    e = Estabilizador(3)
    for _ in range(3):
        e.paso(True)
    assert [e.paso(False), e.paso(False), e.paso(False)] == [True, True, False]

def test_lecturas_alternas_no_encienden():
    e = Estabilizador(3)
    assert [e.paso(v) for v in [True, False, True, False, True, False]] == [False] * 6

def test_etiquetas_segun_configuracion():
    assert VigilanteCamara("puerta", ["persona"], False, ["juan"]).etiquetas() == ["puerta_persona"]
    assert VigilanteCamara("puerta", ["persona", "perro"], True, ["juan", "ana"]).etiquetas() == [
        "puerta_persona", "puerta_perro", "puerta_desconocido", "puerta_juan", "puerta_ana"]

def test_perro_no_configurado_se_ignora():
    v = VigilanteCamara("p", ["persona"], False, [], confirmar=1)
    assert v.procesar({"perro"}, set()) == {"p_persona": False}

def test_identidad_enciende_solo_su_etiqueta():
    v = VigilanteCamara("puerta", ["persona"], True, ["juan", "ana"], confirmar=1)
    r = v.procesar({"persona"}, {"juan"})
    assert r == {"puerta_persona": True, "puerta_desconocido": False,
                 "puerta_juan": True, "puerta_ana": False}

def test_desconocido_no_existe_sin_reconocer():
    v = VigilanteCamara("p", ["persona"], False, ["juan"], confirmar=1)
    assert "p_desconocido" not in v.procesar({"persona"}, set())
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_vigilancia.py -q`. Expected: FAIL.

- [ ] **Step 3: Implementar** `vigilancia.py`. Un `Estabilizador` por etiqueta, creado en `__init__`.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest test_vigilancia.py -q`. Expected: PASS.

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 6: Modelos de visión (`vision_modelos.py`)

**Files:**
- Create: `vision_modelos.py`
- Test: `test_vision_modelos.py`

**Interfaces:**
- Consumes: nada del proyecto. Usa `numpy` y, dentro de las clases, `cv2`.
- Produces:
  - `decodificar_yolo(salida: np.ndarray, umbral: float = 0.5) -> set[str]`. `salida` tiene forma `(1, 84, N)` o `(84, N)`. Clases de interés: `{0: "persona", 16: "perro"}`. Una clase cuenta si al menos un ancla la supera con `umbral`. No hay NMS, porque solo importa si la clase aparece.
  - `class DetectorObjetos(ruta_onnx: str, umbral: float = 0.5)`, con `detectar(imagen_bgr: np.ndarray) -> set[str]`. Usa `cv2.dnn.readNetFromONNX`, entrada 640x640, escala 1/255, `swapRB=True`.
  - `class Reconocedor(ruta_yunet: str, ruta_sface: str, puntuacion_minima: float = 0.8)`, con `embeddings(imagen_bgr: np.ndarray) -> list[np.ndarray]`. Devuelve un vector por rostro detectado, con `cv2.FaceDetectorYN.create`, `alignCrop` y `feature` de `cv2.FaceRecognizerSF`.

Los modelos no se descargan desde el código. Luis los coloca en `modelos/`: `yolov8n.onnx` (exportado con ultralytics en su PC), `face_detection_yunet_2023mar.onnx` y `face_recognition_sface_2021dec.onnx`.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def salida_vacia():
    return np.zeros((1, 84, 8400), np.float32)

def test_decodificar_detecta_persona_y_perro():
    s = salida_vacia()
    s[0, 4 + 0, 10] = 0.9
    s[0, 4 + 16, 20] = 0.7
    assert decodificar_yolo(s, 0.5) == {"persona", "perro"}

def test_decodificar_respeta_umbral():
    s = salida_vacia()
    s[0, 4 + 16, 20] = 0.4
    assert decodificar_yolo(s, 0.5) == set()

def test_decodificar_ignora_otras_clases():
    s = salida_vacia()
    s[0, 4 + 2, 5] = 0.99  # coche
    assert decodificar_yolo(s, 0.5) == set()

def test_modelo_real_no_falla_con_imagen_negra():
    ruta = os.path.join(os.environ.get("PLC_MODELOS", "modelos"), "yolov8n.onnx")
    if not os.path.exists(ruta):
        pytest.skip("modelo no instalado")
    assert DetectorObjetos(ruta).detectar(np.zeros((480, 640, 3), np.uint8)) == set()
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_vision_modelos.py -q`. Expected: FAIL.

- [ ] **Step 3: Implementar** primero `decodificar_yolo` (numpy puro), después las dos clases con imports de `cv2` dentro de sus métodos.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest test_vision_modelos.py -q`. Expected: PASS, o SKIP si el modelo no está.

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 7: Personas, rostros e inscripción

**Files:**
- Create: `registro.py`
- Modify: `app.py` (endpoints de personas; `RECONOCEDOR` a nivel de módulo, por defecto `None` y creado de forma perezosa desde `PLC_MODELOS`)
- Test: `test_registro.py`, `test_app.py`

**Interfaces:**
- Consumes: `Reconocedor.embeddings` (Task 6), `PLC.programa()` y `aplicar` de `app.py`.
- Produces:
  - `identificar(embedding: np.ndarray, rostros: dict[str, np.ndarray], umbral: float = 0.363) -> str | None`. Devuelve el slug con mayor similitud coseno si supera el umbral, o `None`.
  - `promediar(embeddings: list[np.ndarray]) -> np.ndarray`. Promedio de vectores normalizados, vuelto a normalizar.
  - `enrolar(imagenes: list[np.ndarray], reconocedor) -> np.ndarray`. Exige entre 5 y 10 imágenes, cada una con exactamente un rostro. Lanza `ValueError` con el motivo por foto (`"foto 3: sin rostro"`, `"foto 2: varios rostros"`) o `"se requieren al menos 5 fotos válidas"`.
  - `decodificar_imagen(datos: bytes) -> np.ndarray`. Lanza `ValueError` si no es una imagen.
  - `class AlmacenRostros(ruta: str)`: `cargar() -> dict[str, np.ndarray]`, `guardar(slug: str, embedding: np.ndarray) -> None`, `borrar(slug: str) -> bool`. Escritura atómica con `tmp` y `os.replace`, permisos 600.
  - Endpoints:
    - `POST /api/personas` con `{"slug", "nombre"}`: 201. 409 si ya existe. 422 si el programa no valida.
    - `POST /api/personas/<slug>/fotos` con campo multipart `fotos` (5 a 10 archivos): 200 `{"muestras": n}`. 404 si la persona no existe. 422 si `enrolar` falla, sin guardar nada. 503 si no hay modelos.
    - `DELETE /api/personas/<slug>`: quita la persona del programa con `aplicar`. Solo si eso valida, borra el embedding. 422 si una regla la usa.
  - `app.RECONOCEDOR`: en las pruebas se sustituye por un doble con `embeddings`.

Las fotos no se guardan en disco: se decodifican en memoria, se calcula el embedding y se descartan.

- [ ] **Step 1: Escribir las pruebas que fallan** (`test_registro.py`)

```python
class FakeReconocedor:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)  # una lista de embeddings por foto
    def embeddings(self, imagen):
        return self.respuestas.pop(0)

def test_identificar_sobre_umbral():
    v = unit([1.0, 0.0, 0.0])
    assert identificar(v + 0.01, {"juan": v}) == "juan"

def test_identificar_bajo_umbral_es_none():
    assert identificar(unit([0.0, 1.0, 0.0]), {"juan": unit([1.0, 0.0, 0.0])}) is None

def test_identificar_sin_rostros_es_none():
    assert identificar(unit([1.0, 0.0, 0.0]), {}) is None

def test_promediar_devuelve_unitario():
    m = promediar([unit([1.0, 0.0]), unit([0.0, 1.0])])
    assert np.linalg.norm(m) == pytest.approx(1.0)

def test_enrolar_exige_5_fotos():
    with pytest.raises(ValueError):
        enrolar([np.zeros((4, 4, 3))] * 4, FakeReconocedor([[unit([1, 0])]] * 4))

def test_enrolar_rechaza_sin_rostro_o_varios():
    fotos = [np.zeros((4, 4, 3))] * 5
    r = FakeReconocedor([[unit([1, 0])], [], [unit([1, 0])], [unit([1, 0])], [unit([1, 0])]])
    with pytest.raises(ValueError, match="foto 2: sin rostro"):
        enrolar(fotos, r)
    r = FakeReconocedor([[unit([1, 0])], [unit([1, 0]), unit([0, 1])], [unit([1, 0])], [unit([1, 0])], [unit([1, 0])]])
    with pytest.raises(ValueError, match="foto 2: varios rostros"):
        enrolar(fotos, r)

def test_almacen_ida_y_vuelta(tmp_path):
    a = AlmacenRostros(str(tmp_path / "rostros.json"))
    a.guardar("juan", unit([1, 0]))
    assert list(a.cargar()) == ["juan"]
    assert a.borrar("juan") is True and a.borrar("juan") is False
```

- [ ] **Step 2: Escribir las pruebas de los endpoints** (`test_app.py`), con un doble inyectado en `app.RECONOCEDOR` y fotos generadas con `cv2.imencode`.

```python
def test_endpoint_fotos_422_sin_guardar(client_con_persona, rostros_path):
    antes = open(rostros_path).read() if os.path.exists(rostros_path) else None
    r = client_con_persona.post("/api/personas/juan/fotos", data=fotos_multipart(5, sin_rostro_en=2),
                                headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 422
    assert (open(rostros_path).read() if os.path.exists(rostros_path) else None) == antes

def test_borrar_persona_en_uso_422(client_con_regla_de_juan):
    r = client_con_regla_de_juan.delete("/api/personas/juan", headers=AUTH)
    assert r.status_code == 422
    assert "juan" in client_con_regla_de_juan.get("/api/programa", headers=AUTH).get_json()["personas"]

def test_crear_persona_duplicada_409(client_con_persona):
    r = client_con_persona.post("/api/personas", json={"slug": "juan", "nombre": "Juan"}, headers=AUTH)
    assert r.status_code == 409
```

- [ ] **Step 3: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_registro.py test_app.py -q`. Expected: FAIL.

- [ ] **Step 4: Implementar** `registro.py` y los endpoints en `app.py`. Al crear o borrar personas se usa `aplicar`, así que la validación y la recarga en caliente son las mismas que en el resto del programa. El embedding se borra solo después de que `aplicar` tenga éxito.

- [ ] **Step 5: Ejecutar y comprobar que pasan.** Run: `python -m pytest -q`. Expected: todas pasan.

- [ ] **Step 6: Commit** (solo si hay repo).

---

### Task 8: Proceso de visión por cámara (`vision.py`)

**Files:**
- Create: `vision.py`, `deploy/plc-vision@.service`
- Test: `test_vision.py`

**Interfaces:**
- Consumes: `FuenteVideo`, `FuenteCaida`, `ocultar_credenciales` (Task 4); `VigilanteCamara` (Task 5); `DetectorObjetos`, `Reconocedor` (Task 6); `identificar`, `AlmacenRostros` (Task 7).
- Produces:
  - `siguiente_espera(intento: int) -> float`. Devuelve `min(30.0, 2.0 ** intento)`.
  - `class Vision`. Recibe por parámetro: `nombre`, `config` (diccionario de la cámara), `personas`, `abrir_fuente`, `detector`, `reconocedor` (puede ser `None`), `rostros` (diccionario de embeddings), `publicar(valores: dict[str, bool]) -> None`, `reloj` (función que devuelve segundos). Métodos: `paso(imagen: np.ndarray | None) -> dict[str, bool]` (un fotograma), `ejecutar()` (bucle), `apagar()` (publica todo en falso).
  - `leer_config(sesion, base_url: str, token: str, nombre: str) -> tuple[dict, list[str]] | None`. Llama a `GET /api/programa`.
  - CLI: `python vision.py <nombre>`. Variables de entorno: `PLC_URL` (por defecto `http://127.0.0.1:8080`), `PLC_TOKEN` o archivo `.token`, `PLC_MODELOS` (por defecto `modelos`), `PLC_ROSTROS` (por defecto `rostros.json`).

Comportamiento de `ejecutar`:
- Recarga la configuración cada 30 s.
- Si no puede abrir la fuente o la lectura falla, publica todo en falso y reintenta con `siguiente_espera`.
- Publica latido al menos cada 1 s, aunque no cambie nada, para alimentar el watchdog.
- Detecta a la frecuencia de `fps` de la cámara.
- Un rostro se identifica con `identificar` y se pasa como identidad. Un rostro sin coincidencia es `"desconocido"`. Si hay un rostro, también se marca `persona`.
- Al recibir SIGTERM o Ctrl+C publica todo en falso y sale.
- Los logs usan `ocultar_credenciales` para la fuente.

Unidad systemd `deploy/plc-vision@.service`: `ExecStart=/home/TU_USUARIO/plc_domotica/.venv/bin/python vision.py %i`, `Restart=always`, `RestartSec=5`, `EnvironmentFile` con el token. El nombre de `After=` debe coincidir con la unidad del README.

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def test_espera_tope_30_segundos():
    assert [siguiente_espera(i) for i in range(7)] == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]

def test_camara_caida_publica_todo_en_falso(vision_con_fuente_que_falla):
    v, publicados = vision_con_fuente_que_falla  # abrir_fuente lanza FuenteCaida
    v.paso(None)
    assert publicados[-1] == {"puerta_persona": False, "puerta_perro": False}

def test_apagar_publica_todo_en_falso(vision_fake):
    v, publicados = vision_fake
    v.apagar()
    assert all(v is False for v in publicados[-1].values())

def test_ciclo_publica_valores_del_vigilante(vision_fake):
    v, publicados = vision_fake  # detector devuelve {"persona"}, confirmar=3
    for _ in range(3):
        v.paso(np.zeros((4, 4, 3), np.uint8))
    assert publicados[-1]["puerta_persona"] is True

def test_log_no_muestra_credenciales(vision_rtsp_caido, capsys):
    vision_rtsp_caido.paso(None)
    assert "u:p@" not in capsys.readouterr().out
```

- [ ] **Step 2: Ejecutar y comprobar que fallan.** Run: `python -m pytest test_vision.py -q`. Expected: FAIL.

- [ ] **Step 3: Implementar** `vision.py` con dependencias inyectadas. `main()` construye las dependencias reales y `ejecutar()` corre el bucle. Crear `deploy/plc-vision@.service`.

- [ ] **Step 4: Ejecutar y comprobar que pasan.** Run: `python -m pytest test_vision.py -q`. Expected: PASS.

- [ ] **Step 5: Commit** (solo si hay repo).

---

### Task 9: Interfaz web para cámaras y personas

**Files:**
- Modify: `templates/index.html`

**Interfaces:**
- Consumes: `estado.virtuales`, `estado.vision`, `POST /api/personas`, `POST /api/personas/<slug>/fotos`, `DELETE /api/personas/<slug>` (Task 7).
- Produces: en la pestaña Control, las entradas virtuales aparecen en Entradas con la etiqueta "cámara". Una tarjeta "Visión" muestra cada cámara como activa o sin señal, con `hace_s`. En Programa, una tarjeta "Personas" lista personas, permite borrarlas, añadirlas (el slug se genera desde el nombre y el servidor lo valida) y subir de 5 a 10 fotos (`accept="image/jpeg,image/png"`, `multiple`). Los errores del servidor se muestran con `toast()`.

- [ ] **Step 1: Comprobar el estado actual.** Run: `python -m pytest test_app.py -q`. Expected: PASS.

- [ ] **Step 2: Implementar** los cambios en `index.html`, siguiendo el patrón actual: delegación de eventos y atributos `data-*`.

- [ ] **Step 3: Verificar en pantalla.** Repetir la captura móvil de 390 px con el script de `/tmp/shots.py`, añadiendo una cámara y una persona de prueba. Revisar que no aparece la barra roja vacía (regresión de `[hidden]`).

- [ ] **Step 4: Commit** (solo si hay repo).

---

### Task 10: Documentación, pruebas completas y prueba en la Pi

**Files:**
- Modify: `README.md`, `requirements.txt` (verificar)

**Interfaces:**
- Consumes: todo lo anterior.
- Produces: README con sección "Cámaras".

- [ ] **Step 1: Escribir la sección "Cámaras" del README.** Debe cubrir: fuentes (`usb:N`, `csi:N`, `rtsp://...`); colocar los modelos en `modelos/` con sus nombres; `picamera2` desde apt para CSI; inscribir una persona con 5 a 10 fotos; ejemplo de `camaras` y `personas`; las limitaciones de la Task.

- [ ] **Step 2: Ejecutar todo.** Run: `python -m pytest -q`. Expected: todas pasan (las de modelos reales pueden salir como SKIP).

- [ ] **Step 3: Pruebas manuales en la Pi 5** (las hace Luis, porque aquí no hay cámara):
  1. `python vision.py puerta` con la USB: anotar fps reales y uso de CPU con una cámara.
  2. Cámara CSI: revisar que los colores no salgan invertidos. Si salen mal, cambiar el formato en `fuente_video.py`.
  3. RTSP desconectado: las entradas `puerta_*` deben quedar en falso y el proceso debe reintentar con espera creciente.
  4. Matar el proceso de visión: la luz que depende de una entrada virtual debe apagarse en 5 s o menos.
  5. Calibrar el umbral 0.363 con 3 personas y 3 fotos de cada una. Anotar falsos positivos y negativos y ajustar si hace falta.

- [ ] **Step 4: Reportar a Luis** los resultados de cada prueba manual, con cifras.

## Self-review notes

- Cobertura del diseño: metas (USB, CSI, RTSP → Task 4; persona y perro por cámara → Task 5 y 6; identificación y desconocidos → Task 5 y 7; acciones en el PLC → Task 1 y 2), anti-metas (la falla de cámara no detiene el PLC → Task 2 y 8; sin fotos de desconocidos → Task 7), privacidad (embeddings, borrado → Task 7), CPU (medición en Task 10).
- Nombres usados en varias tareas: `FUENTE_RE` (Task 1 → Task 4), `nombres_virtuales` (Task 1 → Task 2), `actualizar_vision` (Task 2 → Task 3 → Task 8), `identificar` y `AlmacenRostros` (Task 7 → Task 8), `VigilanteCamara.procesar` (Task 5 → Task 8).
- Pendiente de decisión de Luis: ejecución por subagentes o nativa.
