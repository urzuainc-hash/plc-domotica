# PLC domótica en Python con editor web

Un PLC de scan (entradas → lógica → salidas) en Python para Raspberry Pi. El programa se escribe en JSON desde el navegador del celular, se valida, se aplica en caliente y se guarda en la Raspberry sin tocar código.

> Aviso: esto no es un PLC certificado. Para cargas de 127/220 V usa relés o contactores con aislamiento, y el paro de emergencia debe cortar la alimentación por hardware, fuera de la Raspberry.

## Archivos

| Archivo | Función |
|---|---|
| `engine.py` | Núcleo: validación, lógica de escalera, bloques TON/TOF/FLANCO, secuencias, interbloqueos y tiempo máximo de motores |
| `hal.py` | Capa de hardware: GPIO real (gpiozero) o simulación en PC |
| `app.py` | Servidor web Flask: API, token y guardado del programa |
| `templates/index.html` | Interfaz móvil: control, editor de programa, ayuda |
| `programa_ejemplo.json` | Ejemplo: luz de pasillo con PIR, luz de sala por botón, ventilador por temperatura, persiana con fines de carrera y dos secuencias programadas |
| `fuente_video.py` | Cámaras USB, CSI (picamera2) y RTSP; oculta las credenciales en los logs |
| `vigilancia.py` | Confirmación por fotogramas y etiquetas de cada cámara (sin dependencias de visión) |
| `vision_modelos.py` | Detector de personas y perros (YOLO) y reconocedor de rostros (YuNet + SFace) |
| `registro.py` | Inscripción de personas, comparación por coseno y guardado de embeddings |
| `vision.py` | Proceso de visión, uno por cámara; publica en el PLC |
| `deploy/plc-vision@.service` | Servicio systemd para una cámara |
| `test_*.py` | Pruebas (sin hardware ni cámara): `python3 -m unittest` |

## Instalación en la Raspberry Pi 5

La Pi 5 usa el chip RP1 para los pines GPIO. `RPi.GPIO` no funciona en esta placa, así que el proyecto usa `gpiozero` con el backend `lgpio`. Necesitas Raspberry Pi OS de 64 bits (es el predeterminado).

```bash
sudo apt update && sudo apt install -y python3-venv python3-lgpio
mkdir -p ~/plc && cd ~/plc      # copia aquí los archivos
python3 -m venv --system-site-packages venv   # --system-site-packages reutiliza python3-lgpio
./venv/bin/pip install -r requirements.txt
./venv/bin/python -m unittest -v test_engine test_app   # opcional: pruebas (sin hardware)
./venv/bin/python app.py
```

Comprueba que los pines responden antes de conectar cargas (cambia `22` por el pin que vayas a usar):

```bash
./venv/bin/python -c "from gpiozero import LED; from time import sleep; l = LED(22); l.on(); sleep(1); l.off(); print('OK')"
```

Si ves `Unable to load any default pin factory`, falta `lgpio`: revisa que el venv tenga `--system-site-packages` o ejecuta `./venv/bin/pip install lgpio`.

Los números de pin son BCM, igual que en la Pi 4 (los de la cabecera de 40 pines). Las entradas de la Pi son de 3,3 V: nunca conectes 5 V directo a un GPIO. Para botones y fines de carrera usa `pull: "up"` y el contacto a GND, sin resistencias externas.

Abre `http://<ip-de-la-raspberry>:8080` en el celular. La primera vez te pedirá el token, que está en el archivo `.token` (o en la variable `PLC_TOKEN` si la defines).

### Arranque automático (systemd)

Crea `/etc/systemd/system/plc.service` (cambia `TU_USUARIO` por tu usuario, por ejemplo `pi` o el que creaste al instalar el sistema):

```ini
[Unit]
Description=PLC domotica
After=network-online.target

[Service]
WorkingDirectory=/home/TU_USUARIO/plc
ExecStart=/home/TU_USUARIO/plc/venv/bin/python app.py
Environment=PLC_IO=gpio
Environment=GPIOZERO_PIN_FACTORY=lgpio
Restart=on-failure
User=TU_USUARIO

[Install]
WantedBy=multi-user.target
```

Luego: `sudo systemctl daemon-reload && sudo systemctl enable --now plc`.

### Acceso desde el celular fuera de casa

No expongas el puerto 8080 a internet. Lo más seguro es una VPN como Tailscale o WireGuard: instalas la app en la Raspberry y en el celular, y entras con la IP de Tailscale.

## Uso

- **Control**: ves entradas, salidas, motores, valores, bloques y secuencias en vivo. Puedes forzar salidas (Auto / ON / OFF), escribir valores de sensores, iniciar o detener secuencias y pulsar Reset de fallas.
- **Programa**: edita el JSON, pulsa **Validar** (te dice el error exacto) y luego **Aplicar al PLC y guardar**. Se aplica al instante; la versión anterior queda como respaldo (**Restaurar versión anterior**).
- **Modo simulación**: con `PLC_IO=sim` (o en una PC sin Raspberry) aparecen botones ON/OFF en las entradas para probar la lógica sin cableado.

### Estructura del programa

```json
{
  "nombre": "Casa",
  "scan_ms": 100,
  "entradas":   {"boton_sala": {"pin": 27, "pull": "up", "invertida": false}},
  "salidas":    {"luz_sala": {"pin": 26, "activa_baja": true}},
  "motores":    {"persiana_sube": {"pin": 5, "activa_baja": true,
                 "interbloqueo": "persiana_baja", "max_s": 30}},
  "marcas":     ["modo_noche"],
  "valores":    {"temp_sala": 22.0},
  "bloques":    {"f_sala": {"tipo": "FLANCO", "entrada": "boton_sala"},
                 "t_pasillo": {"tipo": "TOF", "entrada": "pir_pasillo", "pt_s": 120}},
  "reglas":     [{"bobina": "luz_sala",
                  "si": {"or": [{"and": ["f_sala", {"not": "luz_sala"}]},
                                {"and": [{"not": "f_sala"}, "luz_sala"]}]}}],
  "secuencias": [{"nombre": "Buenas noches", "disparo": {"hora": "23:00"}, "repetir": false,
                  "pasos": [{"poner": {"luz_sala": false}, "tiempo_s": 2},
                            {"poner": {"persiana_baja": true}, "hasta": "fin_abajo", "tiempo_s": 25}]}]
}
```

**Reglas de nombres y pines**
- Nombres: letras, números y `_`, máximo 32 caracteres, únicos entre todos los tipos.
- Pines BCM 2 a 27, cada uno usado una sola vez.

**Tipos de datos**
- `entradas`: lectura digital. `pull` es `up` o `down`. `invertida` la invierte.
- `salidas`: escritura digital. `activa_baja: true` para módulos de relés típicos (el pin va a LOW para encender).
- `motores`: como una salida, con protección. `interbloqueo` apaga ambos si se piden a la vez. `max_s` corta el motor si sigue encendido más de ese tiempo.
- `valores`: números que escribes desde la web o desde un sensor (por ejemplo, con un `curl` a la API).
- `marcas`: bits internos.

**Bloques (`bloques`)**
- `TON`: se activa tras `pt_s` segundos con la entrada encendida.
- `TOF`: se mantiene activo `pt_s` segundos después de apagar la entrada (ideal para luces con PIR).
- `FLANCO`: da un pulso al pulsar (para botones que alternan).

**Expresiones** (en `si`, `hasta`, `disparo.cuando`)
- `"nombre"`: tag (entrada, bobina, bloque o marca).
- `{"and": [...]}`, `{"or": [...]}`, `{"not": x}`.
- `{"cmp": ["temp_sala", ">=", 26]}`: comparación numérica (operadores `> >= < <= == !=`).

**Lógica**
- Varias reglas con la misma `bobina` se combinan con OR.
- Las bobinas se leen del ciclo anterior, así un autoenclavado (`{"or": ["arranque", "marcha"]}` donde `marcha` es la misma bobina) funciona como en un PLC real.

**Secuencias**
- `disparo`: `{"hora": "HH:MM"}` (una vez al día), `{"cuando": expr}` (en el flanco de subida de la expresión) o `null` (solo manual desde la web).
- Cada paso pone salidas mientras esté activo (`poner`) y termina por `tiempo_s`, por `hasta`, o por lo que pase primero.
- `repetir: true` vuelve al primer paso al terminar (requiere al menos un paso con tiempo o condición).
- Lo que pone una secuencia sobrescribe la lógica de reglas, y el ON/OFF manual sobrescribe a ambas (pero no a los interbloqueos).

## Cámaras y reconocimiento de personas

Cada cámara corre en su propio proceso (`vision.py`) y publica cuatro tipos de entradas virtuales, que se usan en reglas, secuencias y temporizadores igual que un sensor:

- `<cam>_persona`: se ve una persona.
- `<cam>_perro`: se ve un perro (genérico, no reconoce a un perro en particular).
- `<cam>_desconocido`: se ve un rostro que no está registrado.
- `<cam>_<persona>`: se reconoce a una persona registrada.

**Fuentes admitidas**

| Fuente | Ejemplo | Notas |
|---|---|---|
| USB | `usb:0` | El número es el índice de `/dev/video`. |
| CSI (Pi Camera) | `csi:0` | Requiere `sudo apt install python3-picamera2` y crear el entorno con `--system-site-packages`. |
| RTSP (IP) | `rtsp://usuario:clave@192.168.1.50/stream1` | Se conecta por TCP con 5 s de espera. La clave no aparece en los logs ni en la web. |

**Modelos**: van en `modelos/` (o en la carpeta de `PLC_MODELOS`). El código no los descarga.

- `yolov8n.onnx`: exportado en una PC con `ultralytics` (`yolo export model=yolov8n.pt format=onnx`).
- `face_detection_yunet_2023mar.onnx` y `face_recognition_sface_2021dec.onnx`: los modelos de OpenCV Zoo.

**Configuración** (en el programa, dentro del editor JSON):

```json
"camaras": {
  "puerta": {"fuente": "usb:0", "fps": 2, "detectar": ["persona", "perro"], "reconocer": true},
  "patio":  {"fuente": "rtsp://usuario:clave@192.168.1.50/stream1", "fps": 1, "detectar": ["perro"]}
},
"personas": {"juan": "Juan"}
```

- `fps`: de 1 a 10. Más fps usa más CPU de la Pi.
- `reconocer: true` activa el reconocimiento de rostros. Sin ello solo se detecta `persona` y `perro`.
- Los nombres de cámara y de persona usan minúsculas, números y `_`, sin acentos ni espacios.

**Inscribir a una persona**: en la pestaña **Programa**, sección **Personas**, escribe el nombre, pulsa **Añadir** y luego **Fotos**. Elige de 5 a 10 fotos JPEG o PNG, cada una con un solo rostro, con buena luz y de frente y de costado. Si una foto no sirve, no se inscribe nada y el aviso dice cuál. Las fotos no se guardan: solo queda el vector del rostro en `rostros.json`. Para borrar a alguien, usa **Borrar**; no se puede si una regla lo usa.

**Ejecutar**: con el PLC en marcha, en otra terminal:

```bash
source .venv/bin/activate
python3 vision.py puerta
```

Para dejarlo como servicio, una unidad por cámara:

```bash
sudo cp deploy/plc-vision@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now plc-vision@puerta
```

Edita antes la unidad para cambiar `TU_USUARIO`. Si cambias la configuración de una cámara (fuente, fps o detectar), reinicia su proceso con `sudo systemctl restart plc-vision@puerta`.

**Seguridad**: si el proceso de visión se detiene o la cámara se desconecta, sus entradas pasan a falso en menos de 5 s, así que ninguna luz ni motor queda encendido por una detección vieja. El PLC sigue funcionando sin cámara.

**Calibración**: el umbral de coincidencia es 0.363 (coseno). Si confunde a dos personas, sube el umbral; si no reconoce a nadie con buena luz, bájalo. Revísalo con 3 personas y 3 fotos de cada una antes de confiar en una cerradura o una alarma.

## Limitaciones y siguientes pasos

- El editor es JSON. Si quieres un editor por formularios (añadir sensores y reglas con botones), es el siguiente paso natural.
- Cambiar el programa en caliente reinicia el estado: los temporizadores y las secuencias en curso vuelven a cero, y las salidas se apagan un instante.
- Si el proceso falla durante la ejecución, todas las salidas se apagan y el PLC queda detenido hasta que cargues el programa de nuevo o reinicies el servicio.
- La visión identifica a una persona solo cuando se ve su rostro. Si está de espaldas o lejos, cuenta como `persona` pero no como identificada.
- La visión corre en CPU. Con varias cámaras a alto fps, la Pi 5 puede saturarse; empieza con 1 o 2 fps por cámara.
- Pendiente para una segunda versión: integración con MQTT o Home Assistant, lectura de sensores 1-Wire (DS18B20) para `valores`, y HTTPS.
