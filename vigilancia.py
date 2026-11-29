"""Lógica de vigilancia de una cámara: confirmación por fotogramas y etiquetas.

Sin dependencias de cv2 ni de modelos: recibe lo que vio la cámara en cada
fotograma y devuelve el valor estable de cada entrada virtual.
"""
from __future__ import annotations


class Estabilizador:
    """Una entrada cambia de estado solo tras `confirmar` lecturas seguidas iguales.

    Evita que un fotograma suelto encienda una luz o una alarma.
    """

    def __init__(self, confirmar=3):
        self.confirmar = confirmar
        self._estado = False
        self._racha = 0

    def paso(self, valor):
        valor = bool(valor)
        if valor == self._estado:
            self._racha = 0
        else:
            self._racha += 1
            if self._racha >= self.confirmar:
                self._estado = valor
                self._racha = 0
        return self._estado


class VigilanteCamara:
    """Convierte lo detectado en un fotograma en las entradas virtuales de la cámara.

    `detectados` son clases vistas ("persona", "perro") y `identidades` son
    "desconocido" o el slug de una persona registrada. Las clases no configuradas
    en `detectar` se ignoran; las identidades solo cuentan si `reconocer` es verdadero.
    """

    def __init__(self, nombre, detectar, reconocer, personas, confirmar=3):
        self.nombre = nombre
        self.detectar = list(detectar)
        self.reconocer = bool(reconocer)
        self.personas = list(personas) if self.reconocer else []
        self._estab = {n: Estabilizador(confirmar) for n in self.etiquetas()}

    def etiquetas(self):
        nombres = [f"{self.nombre}_{clase}" for clase in ("persona", "perro") if clase in self.detectar]
        if self.reconocer:
            nombres.append(f"{self.nombre}_desconocido")
            nombres += [f"{self.nombre}_{slug}" for slug in self.personas]
        return nombres

    def procesar(self, detectados, identidades):
        crudo = {}
        for clase in ("persona", "perro"):
            if clase in self.detectar:
                crudo[f"{self.nombre}_{clase}"] = clase in detectados
        if self.reconocer:
            crudo[f"{self.nombre}_desconocido"] = "desconocido" in identidades
            for slug in self.personas:
                crudo[f"{self.nombre}_{slug}"] = slug in identidades
        return {n: self._estab[n].paso(v) for n, v in crudo.items()}
