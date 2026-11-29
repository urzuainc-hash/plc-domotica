# Diseño: visión por cámara para el PLC domótica

Fecha: 2026-11-29
Estado: aprobado por el usuario

## Intención

Que la Raspberry Pi 5 detecte personas y perros en cada cámara, reconozca a las personas registradas, marque cuando aparece alguien desconocido, y que el PLC decida las acciones con sus reglas de siempre.

## Metas

- Agregar cámaras sin tocar código: basta una entrada nueva en `camaras` del programa JSON.
- Soportar cualquier cámara: USB (`usb:N`), CSI de la Pi (`csi:N`) y cámaras IP por RTSP (`rtsp://...`).
- Detectar personas y perros por cámara, con la clase configurable.
- Reconocer personas de una lista registrada y marcar desconocidas.
- Que las acciones se programen en el PLC con las reglas que ya existen.
- Privacidad: todo local, sin video a la nube, sin fotos guardadas de desconocidos.

## No metas (por ahora)

- Reconocer a un perro específico (solo "perro" en general).
- Grabación de video y NVR.
- Ver el video en vivo desde la web.

## Antimetas

- Que una falla de cámara detenga el PLC.
- Dejar una alarma activa si la visión se cae.
- Guardar fotos de personas desconocidas por defecto.

## Restricciones

- Raspberry Pi 5, CPU únicamente en la primera versión: pocos cuadros por segundo por cámara.
- Datos biométricos: la ley de protección de datos de México los considera sensibles.
- La API del PLC ya existe y está protegida por token.

## Enfoque elegido

**Opción A: todo en la Pi 5.** Detección con un modelo ligero y reconocimiento facial solo cuando aparece una persona. Cada cámara es un proceso de visión independiente que escribe en el PLC por la API.

Descartados por ahora:
- **B. Acelerador Hailo en la Pi.** Se puede agregar después sin cambiar el PLC.
- **C. Servidor de visión aparte (Frigate).** Igual, es un reemplazo del proceso de visión.

## Diseño

### Configuración

```json
"camaras": {
  "puerta": {"fuente": "usb:0", "fps": 2, "detectar": ["persona", "perro"], "reconocer": true},
  "patio":  {"fuente": "rtsp://usuario:clave@192.168.1.50/stream1", "fps": 1, "detectar": ["perro"], "reconocer": false}
},
"personas": {"persona1": "Nombre registrado"}
```

Las claves de `personas` son identificadores válidos del PLC. El nombre visible puede tener acentos.

### Entradas virtuales

Cada cámara crea entradas virtuales de tipo `virtual`, que la visión escribe por la API:

- `<cam>_persona`, `<cam>_perro` según `detectar`.
- `<cam>_desconocido` cuando hay una persona que no es registrada (si `reconocer` es true).
- `<cam>_<persona>` por cada persona registrada (si `reconocer` es true).

Se usan igual que las entradas normales: en `si`, `hasta`, bloques TON/TOF/FLANCO. Si el proceso de visión se detiene, todas se apagan.

### Procesos

- `vision.py`: un proceso por cámara. Lee la fuente, detecta, reconoce, y manda el estado al PLC con `POST /api/vision` (token).
- El PLC no depende de la visión. Si la visión falla, sus entradas virtuales quedan en falso.

### Registro de personas

- Página "Personas" en la web. Se suben de 5 a 10 fotos por persona.
- Se calculan las características faciales y se guardan en un archivo local.
- Las fotos se borran al terminar el registro.
- Se puede borrar una persona en cualquier momento.

### Estabilidad

- Un bloque TOF sostiene cada detección unos segundos después de perderla, para evitar parpadeos.
- Un conteo de cuadros consecutivos evita falsos positivos de un solo cuadro.

## Decisiones tomadas por mí (el usuario puede cambiarlas)

- Solo se guardan las características faciales, no las fotos.
- Las fotos de desconocidos no se guardan.
- El perro es general.
- Todo se procesa en la Pi, sin nube.

## Pendiente

- Modelos concretos de detección y reconocimiento. Se eligen en el plan y se prueban con la cámara USB real.
- Velocidad real en la Pi 5 con una cámara USB: se mide al implementar.
