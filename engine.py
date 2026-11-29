"""Núcleo del PLC: validación del programa, lógica de escalera en JSON,
bloques de tiempo, secuencias y capa de seguridad.

No depende de la web ni del hardware: el hardware entra por una fábrica y el
tiempo por parámetro, así el motor se puede probar en una PC sin Raspberry.
"""
from __future__ import annotations

import copy
import math
import operator
import re
import threading
import time
from datetime import datetime

NOMBRE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
HORA_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PINES_BCM = frozenset(range(2, 28))
OPERADORES = {
    ">": operator.gt, ">=": operator.ge, "<": operator.lt,
    "<=": operator.le, "==": operator.eq, "!=": operator.ne,
}
TIPOS_BLOQUE = ("TON", "TOF", "FLANCO")
TIPOS_BOBINA = ("salida", "motor", "marca")
# Cámaras y personas: nombres en minúsculas, sin acentos ni espacios, porque
# forman parte de los nombres de las entradas virtuales (p. ej. puerta_juan).
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
FUENTE_RE = re.compile(r"^(usb:\d{1,2}|csi:\d{1,2}|rtsp://[^\s/]+\S*)$")
DETECTABLES = ("persona", "perro")
FPS_MIN, FPS_MAX = 1, 10
# Si una cámara no publica en este tiempo, sus entradas virtuales pasan a falso.
VISION_TIMEOUT_S = 5.0
DEFAULTS = {
    "nombre": "", "scan_ms": 100, "entradas": {}, "salidas": {}, "motores": {},
    "marcas": [], "valores": {}, "bloques": {}, "reglas": [], "secuencias": [],
    "camaras": {}, "personas": {},
}


class ErrorPrograma(ValueError):
    def __init__(self, errores):
        self.errores = list(errores)
        super().__init__("; ".join(self.errores))


def _es_numero(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def normalizar(prog):
    out = copy.deepcopy(prog)
    for clave, valor in DEFAULTS.items():
        out.setdefault(clave, copy.deepcopy(valor))
    for cam in out["camaras"].values():
        if isinstance(cam, dict):
            cam.setdefault("fps", 2)
            cam.setdefault("reconocer", False)
    return out


def _nombres_de_camara(cam, c, personas):
    """Entradas virtuales que publica una cámara. Tolerante: lo usa también validar."""
    if not isinstance(c, dict) or not isinstance(c.get("detectar"), list):
        return []
    nombres = [f"{cam}_{clase}" for clase in DETECTABLES if clase in c["detectar"]]
    if c.get("reconocer") is True:
        nombres.append(f"{cam}_desconocido")
        nombres += [f"{cam}_{slug}" for slug in personas]
    return nombres


def nombres_virtuales(prog):
    """Nombre de cada entrada virtual -> cámara que la publica."""
    personas = [p for p in prog.get("personas", {}) if isinstance(p, str)]
    return {nombre: cam
            for cam, c in prog.get("camaras", {}).items()
            for nombre in _nombres_de_camara(cam, c, personas)}


def _errores_camaras(camaras, personas, errores):
    for slug, nombre in personas.items():
        ruta = f"personas.{slug}"
        if not isinstance(slug, str) or not SLUG_RE.match(slug):
            errores.append(f"{ruta}: nombre inválido (minúsculas, números y _; "
                           f"empieza con letra; máx. 31)")
        if not isinstance(nombre, str) or not nombre.strip() or len(nombre) > 40:
            errores.append(f"{ruta}: el nombre visible debe ser texto de 1 a 40 caracteres")

    for cam, c in camaras.items():
        ruta = f"camaras.{cam}"
        if not isinstance(cam, str) or not SLUG_RE.match(cam):
            errores.append(f"{ruta}: nombre inválido (minúsculas, números y _; "
                           f"empieza con letra; máx. 31)")
        if not isinstance(c, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        fuente = c.get("fuente")
        if not isinstance(fuente, str) or not FUENTE_RE.match(fuente):
            errores.append(f"{ruta}: 'fuente' debe ser usb:N, csi:N o rtsp://usuario:clave@host/ruta")
        fps = c.get("fps", 2)
        if not isinstance(fps, int) or isinstance(fps, bool) or not FPS_MIN <= fps <= FPS_MAX:
            errores.append(f"{ruta}: 'fps' debe ser un entero de {FPS_MIN} a {FPS_MAX}")
        det = c.get("detectar")
        if (not isinstance(det, list) or not det or len(set(map(str, det))) != len(det)
                or any(d not in DETECTABLES for d in det)):
            errores.append(f"{ruta}: 'detectar' debe ser una lista sin repetir de "
                           f"{list(DETECTABLES)}, con al menos un elemento")
        if not isinstance(c.get("reconocer", False), bool):
            errores.append(f"{ruta}: 'reconocer' debe ser true o false")


# ------------------------------------------------------------------ expresiones

def _validar_expr(expr, tipos, ruta, errores):
    if isinstance(expr, bool):
        return
    if isinstance(expr, str):
        if expr not in tipos:
            errores.append(f"{ruta}: tag desconocido '{expr}'")
        return
    if isinstance(expr, dict) and len(expr) == 1:
        op, arg = next(iter(expr.items()))
        if op in ("and", "or"):
            if not isinstance(arg, list) or not arg:
                errores.append(f"{ruta}.{op}: debe ser una lista con al menos un elemento")
            else:
                for i, sub in enumerate(arg):
                    _validar_expr(sub, tipos, f"{ruta}.{op}[{i}]", errores)
        elif op == "not":
            _validar_expr(arg, tipos, f"{ruta}.not", errores)
        elif op == "cmp":
            if not (isinstance(arg, list) and len(arg) == 3
                    and isinstance(arg[1], str) and arg[1] in OPERADORES):
                errores.append(f"{ruta}.cmp: use [operando, operador, operando] "
                               f"con operador en {list(OPERADORES)}")
                return
            for operando in (arg[0], arg[2]):
                if isinstance(operando, str):
                    if operando not in tipos:
                        errores.append(f"{ruta}.cmp: tag desconocido '{operando}'")
                elif not _es_numero(operando):
                    errores.append(f"{ruta}.cmp: operando inválido {operando!r}")
        else:
            errores.append(f"{ruta}: operador desconocido '{op}'")
        return
    errores.append(f"{ruta}: expresión inválida {expr!r}")


def _numero(x, env):
    if isinstance(x, str):
        return float(env.get(x, 0.0))
    return float(x)


def evaluar(expr, env):
    """Evalúa una expresión ya validada contra el entorno de tags."""
    if isinstance(expr, bool):
        return expr
    if isinstance(expr, str):
        return bool(env.get(expr, False))
    op, arg = next(iter(expr.items()))
    if op == "and":
        return all(evaluar(e, env) for e in arg)
    if op == "or":
        return any(evaluar(e, env) for e in arg)
    if op == "not":
        return not evaluar(arg, env)
    a, operador, b = arg
    return OPERADORES[operador](_numero(a, env), _numero(b, env))


# ------------------------------------------------------------------- validación

def validar(prog):
    """Devuelve la lista de errores en español (vacía si el programa es válido)."""
    if not isinstance(prog, dict):
        return ["El programa debe ser un objeto JSON"]
    errores = []

    def bloque(clave, tipo):
        valor = prog.get(clave, tipo())
        if not isinstance(valor, tipo):
            errores.append(f"'{clave}' debe ser {'una lista' if tipo is list else 'un objeto'}")
            return tipo()
        return valor

    entradas = bloque("entradas", dict)
    salidas = bloque("salidas", dict)
    motores = bloque("motores", dict)
    marcas = bloque("marcas", list)
    valores = bloque("valores", dict)
    bloques = bloque("bloques", dict)
    reglas = bloque("reglas", list)
    secuencias = bloque("secuencias", list)
    camaras = bloque("camaras", dict)
    personas = bloque("personas", dict)
    _errores_camaras(camaras, personas, errores)

    scan_ms = prog.get("scan_ms", 100)
    if not _es_numero(scan_ms) or not 10 <= scan_ms <= 5000:
        errores.append("'scan_ms' debe ser un número entre 10 y 5000")

    tipos = {}
    pines = {}

    def registrar(nombre, tipo, ruta):
        if not isinstance(nombre, str) or not NOMBRE_RE.match(nombre):
            errores.append(f"{ruta}: nombre inválido {nombre!r} (letras, números y _; máx. 32)")
        elif nombre in tipos:
            errores.append(f"{ruta}: '{nombre}' ya está definido como {tipos[nombre]}")
        else:
            tipos[nombre] = tipo

    def usar_pin(pin, ruta):
        if not isinstance(pin, int) or isinstance(pin, bool) or pin not in PINES_BCM:
            errores.append(f"{ruta}: pin BCM inválido {pin!r} (use 2 a 27)")
        elif pin in pines:
            errores.append(f"{ruta}: el pin {pin} ya lo usa {pines[pin]}")
        else:
            pines[pin] = ruta

    # Pasada 1: nombres, pines y datos básicos de cada bloque
    for n, c in entradas.items():
        ruta = f"entradas.{n}"
        registrar(n, "entrada", ruta)
        if not isinstance(c, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        usar_pin(c.get("pin"), ruta)
        if c.get("pull", "up") not in ("up", "down"):
            errores.append(f"{ruta}: 'pull' debe ser 'up' o 'down'")
        if not isinstance(c.get("invertida", False), bool):
            errores.append(f"{ruta}: 'invertida' debe ser true o false")

    for n, c in salidas.items():
        ruta = f"salidas.{n}"
        registrar(n, "salida", ruta)
        if not isinstance(c, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        usar_pin(c.get("pin"), ruta)
        if not isinstance(c.get("activa_baja", False), bool):
            errores.append(f"{ruta}: 'activa_baja' debe ser true o false")

    for n, c in motores.items():
        ruta = f"motores.{n}"
        registrar(n, "motor", ruta)
        if not isinstance(c, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        usar_pin(c.get("pin"), ruta)
        if not isinstance(c.get("activa_baja", False), bool):
            errores.append(f"{ruta}: 'activa_baja' debe ser true o false")
        il = c.get("interbloqueo")
        if il is not None and (not isinstance(il, str) or il not in motores or il == n):
            errores.append(f"{ruta}: 'interbloqueo' debe ser otro motor definido en 'motores' o null")
        mx = c.get("max_s")
        if mx is not None and (not _es_numero(mx) or mx <= 0):
            errores.append(f"{ruta}: 'max_s' debe ser un número > 0 o null")

    for n in marcas:
        registrar(n, "marca", f"marcas.{n}" if isinstance(n, str) else "marcas")

    for n, v in valores.items():
        registrar(n, "valor", f"valores.{n}")
        if not _es_numero(v):
            errores.append(f"valores.{n}: debe ser un número")

    for n, c in bloques.items():
        ruta = f"bloques.{n}"
        registrar(n, "bloque", ruta)
        if not isinstance(c, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        if c.get("tipo") not in TIPOS_BLOQUE:
            errores.append(f"{ruta}: 'tipo' debe ser TON, TOF o FLANCO")
        if c.get("tipo") in ("TON", "TOF"):
            pt = c.get("pt_s")
            if not _es_numero(pt) or pt <= 0:
                errores.append(f"{ruta}: 'pt_s' debe ser un número > 0 para {c.get('tipo')}")

    # Entradas virtuales de cada cámara: se registran como tags de solo lectura
    # ("virtual" no es bobina), así chocan con cualquier otro nombre.
    slugs = [s for s in personas if isinstance(s, str)]
    for cam, c in camaras.items():
        for n in _nombres_de_camara(cam, c, slugs):
            registrar(n, "virtual", f"camaras.{cam}")

    # Pasada 2: referencias y expresiones (ya existen todos los tags)

    for n, c in bloques.items():
        if isinstance(c, dict):
            if "entrada" not in c:
                errores.append(f"bloques.{n}: falta 'entrada'")
            else:
                _validar_expr(c["entrada"], tipos, f"bloques.{n}.entrada", errores)

    for i, r in enumerate(reglas):
        ruta = f"reglas[{i}]"
        if not isinstance(r, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        bob = r.get("bobina")
        if not isinstance(bob, str) or tipos.get(bob) not in TIPOS_BOBINA:
            errores.append(f"{ruta}: 'bobina' debe ser una salida, motor o marca (recibido {bob!r})")
        if "si" not in r:
            errores.append(f"{ruta}: falta 'si'")
        else:
            _validar_expr(r["si"], tipos, f"{ruta}.si", errores)

    nombres_seq = set()
    for i, s in enumerate(secuencias):
        ruta = f"secuencias[{i}]"
        if not isinstance(s, dict):
            errores.append(f"{ruta}: debe ser un objeto")
            continue
        nombre = s.get("nombre")
        if not isinstance(nombre, str) or not nombre.strip():
            errores.append(f"{ruta}: falta 'nombre'")
        elif nombre in nombres_seq:
            errores.append(f"{ruta}: secuencia duplicada '{nombre}'")
        else:
            nombres_seq.add(nombre)
        d = s.get("disparo")
        if d is not None:
            if not isinstance(d, dict) or len(d) != 1 or not ("hora" in d or "cuando" in d):
                errores.append(f"{ruta}: 'disparo' debe ser {{\"hora\": \"HH:MM\"}}, "
                               f"{{\"cuando\": expresión}} o null")
            elif "hora" in d:
                if not isinstance(d["hora"], str) or not HORA_RE.match(d["hora"]):
                    errores.append(f"{ruta}: 'hora' debe tener formato HH:MM (24 h)")
            else:
                _validar_expr(d["cuando"], tipos, f"{ruta}.disparo.cuando", errores)
        if not isinstance(s.get("repetir", False), bool):
            errores.append(f"{ruta}: 'repetir' debe ser true o false")
        pasos = s.get("pasos")
        if not isinstance(pasos, list) or not pasos:
            errores.append(f"{ruta}: 'pasos' debe ser una lista con al menos un paso")
            continue
        temporizado = False
        for j, p in enumerate(pasos):
            rp = f"{ruta}.pasos[{j}]"
            if not isinstance(p, dict):
                errores.append(f"{rp}: debe ser un objeto")
                continue
            poner = p.get("poner", {})
            if not isinstance(poner, dict):
                errores.append(f"{rp}: 'poner' debe ser un objeto {{tag: true/false}}")
            else:
                for tag, val in poner.items():
                    if tipos.get(tag) not in TIPOS_BOBINA:
                        errores.append(f"{rp}.poner: '{tag}' no es salida, motor ni marca")
                    if not isinstance(val, bool):
                        errores.append(f"{rp}.poner.{tag}: debe ser true o false")
            t = p.get("tiempo_s")
            if t is not None:
                if not _es_numero(t) or t <= 0:
                    errores.append(f"{rp}: 'tiempo_s' debe ser un número > 0")
                else:
                    temporizado = True
            if p.get("hasta") is not None:
                _validar_expr(p["hasta"], tipos, f"{rp}.hasta", errores)
                temporizado = True
        if s.get("repetir") and not temporizado:
            errores.append(f"{ruta}: 'repetir' necesita al menos un paso con 'tiempo_s' o 'hasta'")

    return errores


# ------------------------------------------------------------------ bloques

def _actualizar_bloque(st, c, entrada, ahora):
    tipo = c["tipo"]
    if tipo == "FLANCO":
        st["q"] = entrada and not st["previa"]
        st["previa"] = entrada
    elif tipo == "TON":
        if entrada:
            if st["t0"] is None:
                st["t0"] = ahora
            st["q"] = ahora - st["t0"] >= c["pt_s"]
        else:
            st["t0"] = None
            st["q"] = False
    else:  # TOF: se mantiene activo pt_s segundos tras soltar la entrada
        if entrada:
            st["q"] = True
            st["t0"] = None
        elif st["q"]:
            if st["t0"] is None:
                st["t0"] = ahora
            if ahora - st["t0"] >= c["pt_s"]:
                st["q"] = False
                st["t0"] = None
    return st["q"]


def _paso_cumplido(paso, t_inicio, env, ahora):
    t = paso.get("tiempo_s")
    h = paso.get("hasta")
    if t is None and h is None:
        return True
    if t is not None and ahora - t_inicio >= t:
        return True
    return h is not None and evaluar(h, env)


# ------------------------------------------------------------------ PLC

class PLC:
    """Motor de scan. Todas las operaciones públicas son seguras entre hilos."""

    def __init__(self, fabrica):
        self._fabrica = fabrica
        self._lock = threading.RLock()
        self._parar = threading.Event()
        self._hilo = None
        self._deseado = False
        self.prog = None
        self.hw = None
        self.error = None
        self.tipos = {}

    # ---------------- carga de programa (en caliente) ----------------
    def cargar(self, programa):
        errores = validar(programa)
        if errores:
            raise ErrorPrograma(errores)
        nuevo = normalizar(programa)
        with self._lock:
            anterior = self.prog
            self._apagar()
            if self.hw is not None:
                self.hw.cerrar()
                self.hw = None
            try:
                self.hw = self._fabrica(nuevo)
            except Exception:
                if anterior is not None:  # vuelve al programa anterior
                    self.hw = self._fabrica(anterior)
                raise
            self.prog = nuevo
            self._reiniciar()
            self.error = None
        if self._deseado:
            self.arrancar()

    def _reiniciar(self):
        p = self.prog
        self.tipos = {}
        for clave, tipo in (("entradas", "entrada"), ("salidas", "salida"), ("motores", "motor"),
                            ("marcas", "marca"), ("valores", "valor"), ("bloques", "bloque")):
            for n in p[clave]:
                self.tipos[n] = tipo
        self.virtuales = {n: False for n in nombres_virtuales(p)}
        for n in self.virtuales:
            self.tipos[n] = "virtual"
        self._vision = {}  # cámara -> (instante monótono de la última publicación, valores)
        self.entradas = {n: False for n in p["entradas"]}
        self.logicos = {n: False for n in [*p["salidas"], *p["motores"], *p["marcas"]]}
        self.valores = {n: float(v) for n, v in p["valores"].items()}
        self.bloques = {n: {"q": False, "t0": None, "previa": False} for n in p["bloques"]}
        self.seq = {s["nombre"]: {"activa": False, "paso": 0, "t_paso": None,
                                  "ultimo": None, "previa": False}
                    for s in p["secuencias"] if isinstance(s, dict)}
        self.forzados = {}
        self.fallas = {}
        self.alarmas = []
        self.on_since = {n: None for n in p["motores"]}
        self.ciclos = 0

    def programa(self):
        with self._lock:
            return copy.deepcopy(self.prog)

    # ---------------- visión (entradas virtuales) ----------------
    def actualizar_vision(self, camara, valores, ahora=None):
        """Latido de una cámara: publica el valor de sus entradas virtuales."""
        ahora = time.monotonic() if ahora is None else ahora
        with self._lock:
            if self.prog is None or camara not in self.prog["camaras"]:
                raise ValueError(f"cámara desconocida '{camara}'")
            if not isinstance(valores, dict):
                raise ValueError("'valores' debe ser un objeto {entrada: true/false}")
            duenas = nombres_virtuales(self.prog)
            for n, v in valores.items():
                if duenas.get(n) != camara:
                    raise ValueError(f"'{n}' no pertenece a la cámara '{camara}'")
                if not isinstance(v, bool):
                    raise ValueError(f"'{n}' debe ser true o false")
            self._vision[camara] = (ahora, dict(valores))

    def _virtuales_vigentes(self, ahora):
        """Valores de las entradas virtuales; una cámara sin latido reciente cuenta como apagada."""
        out = {n: False for n in self.virtuales}
        for cam, (ts, valores) in self._vision.items():
            if ahora - ts <= VISION_TIMEOUT_S:
                out.update(valores)
        return out

    # ---------------- E/S ----------------
    def _apagar(self):
        if self.prog is None or self.hw is None:
            return
        salidas = [*self.prog["salidas"], *self.prog["motores"]]
        try:
            self.hw.escribir({n: False for n in salidas})
        except Exception:
            pass
        for n in salidas:
            self.logicos[n] = False

    # ---------------- un ciclo de scan ----------------
    def scan(self, ahora=None, pared=None):
        ahora = time.monotonic() if ahora is None else ahora
        pared = datetime.now() if pared is None else pared
        with self._lock:
            if self.error or self.hw is None:
                return
            p = self.prog
            self.entradas = dict(self.hw.leer())
            self.virtuales = self._virtuales_vigentes(ahora)
            # Las bobinas se leen del ciclo anterior (así funcionan los autoenclavados)
            env = {**self.entradas, **self.virtuales, **self.logicos, **self.valores}

            for n, c in p["bloques"].items():
                env[n] = _actualizar_bloque(self.bloques[n], c, evaluar(c["entrada"], env), ahora)

            pedido = {n: False for n in self.logicos}
            for r in p["reglas"]:
                if evaluar(r["si"], env):
                    pedido[r["bobina"]] = True  # varias reglas a una bobina = OR

            for s in p["secuencias"]:
                self._disparar(s, env, ahora, pared)
            sobre = {}
            for s in p["secuencias"]:
                sobre.update(self._avanzar(s, env, ahora))
            pedido.update(sobre)          # las secuencias sobrescriben la lógica
            pedido.update(self.forzados)  # el forzado manual gana (no a los interbloqueos)

            self.alarmas = []
            self._seguridad(pedido, ahora)

            self.hw.escribir({n: pedido[n] for n in [*p["salidas"], *p["motores"]]})
            self.logicos = pedido
            self.ciclos += 1

    def _disparar(self, s, env, ahora, pared):
        d = s.get("disparo")
        if not d:
            return
        st = self.seq[s["nombre"]]
        if "hora" in d:
            clave = pared.strftime("%Y-%m-%d ") + d["hora"]
            if pared.strftime("%H:%M") == d["hora"] and st["ultimo"] != clave:
                st["ultimo"] = clave
                self._arrancar(s["nombre"])
        else:
            actual = evaluar(d["cuando"], env)
            if actual and not st["previa"]:
                self._arrancar(s["nombre"])
            st["previa"] = actual

    def _arrancar(self, nombre):
        st = self.seq[nombre]
        if not st["activa"]:
            st.update(activa=True, paso=0, t_paso=None)

    def _avanzar(self, s, env, ahora):
        st = self.seq[s["nombre"]]
        sobre = {}
        if not st["activa"]:
            return sobre
        pasos = s["pasos"]
        visitas = 0
        while st["activa"] and visitas <= 2 * len(pasos) + 2:
            visitas += 1
            if st["paso"] >= len(pasos):
                if not s.get("repetir"):
                    st.update(activa=False, paso=0, t_paso=None)
                    break
                st["paso"] = 0
            paso = pasos[st["paso"]]
            sobre.update(paso.get("poner", {}))
            if st["t_paso"] is None:
                st["t_paso"] = ahora
            if not _paso_cumplido(paso, st["t_paso"], env, ahora):
                break
            st["paso"] += 1
            st["t_paso"] = None
        return sobre

    def _seguridad(self, pedido, ahora):
        motores = self.prog["motores"]
        # 1) Interbloqueo: dos motores que se oponen pedidos a la vez -> ambos apagados
        for m, c in motores.items():
            otro = c.get("interbloqueo")
            if otro and pedido[m] and pedido[otro]:
                pedido[m] = False
                pedido[otro] = False
                self.alarmas.append(f"Interbloqueo: {m} y {otro} pedidos a la vez; ambos apagados")
        # 2) Tiempo máximo de marcha: si se pasa, falla hasta soltar el mando o Reset
        for m, c in motores.items():
            if not pedido[m]:
                self.on_since[m] = None
                self.fallas.pop(m, None)
                continue
            if self.on_since[m] is None:
                self.on_since[m] = ahora
            maximo = c.get("max_s")
            if maximo and m not in self.fallas and ahora - self.on_since[m] >= maximo:
                self.fallas[m] = f"tiempo máximo de {maximo} s superado"
            if m in self.fallas:
                pedido[m] = False

    # ---------------- mandos desde la web ----------------
    def forzar(self, nombre, modo):
        with self._lock:
            if self.tipos.get(nombre) not in TIPOS_BOBINA:
                raise ValueError(f"'{nombre}' no es una salida, motor ni marca")
            if modo == "auto":
                self.forzados.pop(nombre, None)
            elif modo in ("on", "off"):
                self.forzados[nombre] = modo == "on"
            else:
                raise ValueError("el modo debe ser on, off o auto")

    def escribir_valor(self, nombre, valor):
        with self._lock:
            if self.tipos.get(nombre) != "valor":
                raise ValueError(f"'{nombre}' no es un valor")
            if not _es_numero(valor):
                raise ValueError("el valor debe ser un número finito")
            self.valores[nombre] = float(valor)

    def secuencia(self, nombre, accion):
        with self._lock:
            if nombre not in self.seq:
                raise ValueError(f"secuencia desconocida '{nombre}'")
            if accion == "iniciar":
                self._arrancar(nombre)
            elif accion == "detener":
                self.seq[nombre].update(activa=False, paso=0, t_paso=None)
            else:
                raise ValueError("la acción debe ser iniciar o detener")

    def reset_fallas(self):
        with self._lock:
            self.fallas.clear()
            for m in self.on_since:
                self.on_since[m] = None

    def simular_entrada(self, nombre, valor):
        with self._lock:
            if not hasattr(self.hw, "set_entrada"):
                raise RuntimeError("Solo disponible en modo simulación (PLC_IO=sim)")
            if nombre not in self.entradas:
                raise ValueError(f"entrada desconocida '{nombre}'")
            self.hw.set_entrada(nombre, valor)

    def _estado_vision(self):
        ahora = time.monotonic()
        out = {}
        for cam in (self.prog or {}).get("camaras", {}):
            ts = self._vision.get(cam, (None, None))[0]
            out[cam] = {"activa": ts is not None and ahora - ts <= VISION_TIMEOUT_S,
                        "hace_s": None if ts is None else round(ahora - ts, 2)}
        return out

    def estado(self):
        with self._lock:
            p = self.prog or {}
            secuencias = {}
            for s in p.get("secuencias", []):
                st = self.seq[s["nombre"]]
                i = st["paso"]
                nombre_paso = ""
                if st["activa"] and i < len(s["pasos"]):
                    nombre_paso = s["pasos"][i].get("nombre", f"Paso {i + 1}")
                secuencias[s["nombre"]] = {"activa": st["activa"], "paso": i,
                                           "pasos": len(s["pasos"]), "paso_nombre": nombre_paso}
            return {
                "programa": p.get("nombre", ""),
                "simulacion": hasattr(self.hw, "set_entrada"),
                "ciclos": self.ciclos,
                "scan_ms": p.get("scan_ms", 100),
                "error": self.error,
                "tipos": dict(self.tipos),
                "entradas": dict(self.entradas),
                "virtuales": dict(self.virtuales),
                "personas": dict(p.get("personas", {})),
                "vision": self._estado_vision(),
                "salidas": {n: self.logicos[n] for n in [*p.get("salidas", {}), *p.get("motores", {})]},
                "marcas": {n: self.logicos[n] for n in p.get("marcas", [])},
                "valores": dict(self.valores),
                "bloques": {n: b["q"] for n, b in self.bloques.items()},
                "forzados": dict(self.forzados),
                "fallas": dict(self.fallas),
                "alarmas": self.alarmas + [f"{m}: {r}" for m, r in self.fallas.items()],
                "secuencias": secuencias,
            }

    # ---------------- hilo de scan ----------------
    def arrancar(self):
        with self._lock:
            self._deseado = True
        if self._hilo is not None and self._hilo.is_alive():
            return
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, name="plc-scan", daemon=True)
        self._hilo.start()

    def _bucle(self):
        while not self._parar.is_set():
            t0 = time.perf_counter()
            try:
                self.scan()
            except Exception as exc:  # falla segura: salidas apagadas y PLC detenido
                with self._lock:
                    self._apagar()
                    self.error = f"{type(exc).__name__}: {exc}"
                return
            espera = (self.prog or {}).get("scan_ms", 100) / 1000 - (time.perf_counter() - t0)
            if espera > 0:
                self._parar.wait(espera)

    def detener(self):
        with self._lock:
            self._deseado = False
        self._parar.set()
        hilo = self._hilo
        if hilo is not None and hilo.is_alive() and hilo is not threading.current_thread():
            hilo.join(timeout=2)
        with self._lock:
            self._apagar()

    def cerrar(self):
        self.detener()
        with self._lock:
            if self.hw is not None:
                self.hw.cerrar()
                self.hw = None
