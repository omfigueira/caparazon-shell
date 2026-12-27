#!/usr/bin/env python3
"""Da la tecla Meta al menú de Caparazón y sabe devolvérsela a Plasma.

KGlobalAccel no dispara ninguna de las dos acciones cuando comparten atajo, y
plasmashell usa Meta para su lanzador. ``aplicar`` se la quita y apunta en el
respaldo qué había, en el archivo y en caliente; ``restaurar`` lo deshace sólo
donde nadie haya cambiado el atajo después.

kglobalacceld guarda los atajos en memoria y puede reescribir el archivo: por
eso se cambian los dos sitios.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from respaldo import (  # noqa: E402
    OCUPADO,
    OcupadoError,
    Respaldo,
    es_especial,
    escribir,
    huella,
    informar,
    tomar_cerrojo,
)

SERVICIO = "net.local.quickshell-2.desktop"
SECCION = f"[services][{SERVICIO}]"
TECLA = "Meta"
PLASMA = "[plasmashell]"
LANZADOR = "activate application launcher"
ACCION = f"['plasmashell','{LANZADOR}','','']"
# Códigos de Qt: Key_Meta y AltModifier|Key_F1.
CODIGOS = {"Meta": 16777250, "Alt+F1": 150994992}


def teclas(valor: str) -> list[str]:
    r"""Teclas activas de un valor de KConfig: ``Meta\tAlt+F1,<defecto>,...``."""
    return [
        tecla
        for tecla in valor.split(",", 1)[0].split(r"\t")
        if tecla not in ("", "none")
    ]


def sin_meta(activas: list[str]) -> list[str]:
    """Las mismas teclas sin Meta; si no queda ninguna, Alt+F1."""
    return [tecla for tecla in activas if tecla != TECLA] or ["Alt+F1"]


def poner_activas(valor: str, activas: list[str]) -> str:
    """Cambia sólo el primer campo: el valor por defecto y el nombre siguen."""
    _, coma, resto = valor.partition(",")
    return r"\t".join(activas) + coma + resto


class Archivo:
    """kglobalshortcutsrc línea a línea, sin reordenar nada."""

    def __init__(self, texto: str) -> None:
        self.lineas = texto.splitlines(keepends=True)

    def texto(self) -> str:
        """Contenido actual."""
        return "".join(self.lineas)

    def rango(self, seccion: str) -> tuple[int, int] | None:
        """Líneas de una sección: cabecera incluida, siguiente cabecera no."""
        for inicio, linea in enumerate(self.lineas):
            if linea.strip() == seccion:
                fin = inicio + 1
                while fin < len(self.lineas) and self.lineas[fin][:1] != "[":
                    fin += 1
                return inicio, fin
        return None

    def _linea(self, seccion: str, clave: str) -> int | None:
        rango = self.rango(seccion)
        if rango is None:
            return None
        for numero in range(rango[0] + 1, rango[1]):
            if self.lineas[numero].startswith(f"{clave}="):
                return numero
        return None

    def leer(self, seccion: str, clave: str) -> str | None:
        """Valor de una clave, o ``None`` si no está."""
        numero = self._linea(seccion, clave)
        if numero is None:
            return None
        return self.lineas[numero].rstrip("\n").partition("=")[2]

    def poner(self, seccion: str, clave: str, valor: str) -> None:
        """Escribe una clave; crea la sección al final si falta."""
        numero = self._linea(seccion, clave)
        linea = f"{clave}={valor}\n"
        if numero is not None:
            self.lineas[numero] = linea
            return
        rango = self.rango(seccion)
        if rango is not None:
            self.lineas.insert(rango[0] + 1, linea)
            return
        if self.lineas:
            if not self.lineas[-1].endswith("\n"):
                self.lineas[-1] += "\n"
            self.lineas.append("\n")
        self.lineas += [f"{seccion}\n", linea]

    def quitar(self, seccion: str) -> None:
        """Quita una sección entera y la línea en blanco que la separaba."""
        rango = self.rango(seccion)
        if rango is None:
            return
        inicio, fin = rango
        if fin == len(self.lineas) and inicio and not self.lineas[inicio - 1].strip():
            inicio -= 1
        del self.lineas[inicio:fin]

    def otra_accion_con_meta(self) -> str | None:
        """Otra acción que ya use Meta a secas, si el usuario se la dio."""
        seccion = ""
        for linea in self.lineas:
            if linea[:1] == "[":
                seccion = linea.strip()
                continue
            clave, igual, valor = linea.strip().partition("=")
            if seccion == SECCION or (seccion, clave) == (PLASMA, LANZADOR):
                continue
            if igual and TECLA in teclas(valor):
                return f"{seccion} {clave}"
        return None


# --- KGlobalAccel en caliente ------------------------------------------------


def hay_sesion() -> bool:
    """Si hay un bus al que hablar: sin él, gdbus intentaría arrancar uno."""
    bus = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / "bus"
    return bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")) or bus.exists()


def llamar(metodo: str, *argumentos: str) -> str | None:
    """Llama a KGlobalAccel; ``None`` si no hay sesión o no responde."""
    gdbus = shutil.which("gdbus")
    if gdbus is None or not hay_sesion():
        return None
    try:
        proceso = subprocess.run(
            [
                gdbus, "call", "--session", "--timeout", "5",
                "--dest", "org.kde.kglobalaccel",
                "--object-path", "/kglobalaccel",
                "--method", f"org.kde.KGlobalAccel.{metodo}",
                *argumentos,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proceso.stdout if proceso.returncode == 0 else None


def leer_vivo() -> list[list[int]] | None:
    """Combinaciones que tiene ahora el lanzador de Plasma."""
    salida = llamar("shortcutKeys", ACCION)
    if salida is None:
        return None
    try:
        valor = ast.literal_eval(re.sub(r"@\S+ ", "", salida.strip()))
        return sorted([int(codigo) for codigo in grupo[0]] for grupo in valor[0])
    except (ValueError, SyntaxError, TypeError, IndexError):
        return None


def poner_vivo(combinaciones: list[list[int]]) -> bool:
    """Asigna combinaciones al lanzador y comprueba que han quedado."""
    lista = ",".join(f"({combinacion},)" for combinacion in combinaciones)
    # 4 = NoAutoloading: manda este valor y no el que hubiera guardado.
    llamar("setShortcutKeys", ACCION, f"[{lista}]", "4")
    return leer_vivo() == sorted(combinaciones)


def combinacion(tecla: str) -> list[int]:
    """Combinación de Qt para una de las teclas que maneja el instalador."""
    return [CODIGOS[tecla], 0, 0, 0]


# --- órdenes -----------------------------------------------------------------


def leer(ruta: Path) -> str:
    """Lee el archivo sin perder nada: puede llevar bytes que no son UTF-8."""
    return ruta.read_bytes().decode("utf-8", "surrogateescape")


def codificar(archivo: Archivo) -> bytes:
    """Inversa de ``leer``."""
    return archivo.texto().encode("utf-8", "surrogateescape")


def apuntar(carpeta: Path, estado: dict) -> None:
    """Guarda en el manifiesto cómo estaban los atajos."""
    with Respaldo.abierto(carpeta) as respaldo:
        respaldo.datos["atajos"] = estado


def aplicar(ruta: Path, carpeta: Path, *, simular: bool) -> int:
    """Asigna Meta al menú y se la quita al lanzador de Plasma."""
    archivo = Archivo(leer(ruta) if ruta.exists() else "")
    estado = Respaldo(carpeta).datos.get("atajos")
    if estado is not None and estado.get("huella") and archivo.rango(SECCION):
        # Ya se asignó en su día: si el usuario lo cambió, manda él.
        return 0
    lanzador = archivo.leer(PLASMA, LANZADOR)
    quitar = lanzador is not None and TECLA in teclas(lanzador)
    vivo = leer_vivo()
    quitar_vivo = combinacion(TECLA) in (vivo or [])
    if simular:
        informar(f"  atajo      {TECLA} -> menú de Caparazón ({ruta})")
        if quitar or quitar_vivo or lanzador is None:
            informar(
                f"  atajo      el lanzador de Plasma deja {TECLA} y se queda Alt+F1"
            )
        return 0
    if estado is None:
        estado = {
            "existia": ruta.exists(),
            "seccion": archivo.leer(SECCION, "_launch"),
            "habia_seccion": archivo.rango(SECCION) is not None,
            "lanzador": lanzador,
        }
    archivo.poner(SECCION, "_launch", TECLA)
    if quitar:
        nuevas = sin_meta(teclas(lanzador))
        archivo.poner(PLASMA, LANZADOR, poner_activas(lanzador, nuevas))
        estado["lanzador_nuevo"] = nuevas
    if quitar_vivo:
        estado["vivo"] = vivo
        restantes = [grupo for grupo in vivo if grupo != combinacion(TECLA)]
        estado["vivo_nuevo"] = restantes or [combinacion("Alt+F1")]
    # Primero el apunte: si algo se corta después, se sabe cómo volver.
    apuntar(carpeta, estado)
    escribir(ruta, codificar(archivo))
    estado["huella"] = huella(ruta)
    apuntar(carpeta, estado)
    if quitar_vivo and not poner_vivo(estado["vivo_nuevo"]):
        informar(
            "AVISO: Plasma no soltó Meta en caliente; se aplicará al reiniciar sesión."
        )
    return 0


def restaurar_vivo(estado: dict, *, simular: bool) -> None:
    """Devuelve Meta al lanzador en la sesión actual, si sigue como lo dejamos."""
    if "vivo" not in estado:
        return
    actual = leer_vivo()
    if actual == sorted(estado["vivo"]):
        return
    if actual is None:
        informar("  atajo      sin sesión de KDE a mano: Meta vuelve al iniciar sesión")
    elif actual != sorted(estado["vivo_nuevo"]):
        informar("  conservar  atajo del lanzador de Plasma (lo cambiaste después)")
    else:
        informar("  restaurar  Meta en el lanzador de Plasma (en caliente)")
        if not simular and not poner_vivo(estado["vivo"]):
            informar("AVISO: Plasma no aceptó Meta en caliente; reinicia la sesión.")


def contenido_final(
    ruta: Path, copia: Path | None, estado: dict, archivo: Archivo
) -> bytes | None:
    """Cómo queda el archivo sin nuestros cambios; ``None`` si sobra."""
    if not estado["existia"] and not archivo.texto().strip():
        return None
    if copia is not None and estado.get("huella") == huella(ruta):
        # Nadie lo ha tocado desde entonces: el original, byte a byte.
        return copia.read_bytes()
    return codificar(archivo)


def restaurar_archivo(ruta: Path, copia: Path | None, final: bytes | None) -> None:
    """Escribe el resultado, sin tocar el archivo si ya está así."""
    if final is None:
        ruta.unlink()
        return
    if final != ruta.read_bytes():
        escribir(ruta, final)
    if copia is not None and final == copia.read_bytes():
        # Mismo contenido que al principio: también la misma fecha.
        with contextlib.suppress(OSError):
            shutil.copystat(copia, ruta)


def restaurar(ruta: Path, carpeta: Path, *, simular: bool) -> int:
    """Deshace ``aplicar`` respetando lo que el usuario cambió después."""
    respaldo = Respaldo(carpeta)
    estado = respaldo.datos.get("atajos")
    if estado is None:
        return 0
    archivo = Archivo(leer(ruta) if ruta.exists() else "")

    ajena = archivo.otra_accion_con_meta()
    if ajena is not None and "lanzador_nuevo" in estado:
        informar(f"  conservar  {TECLA} es ahora de otra acción: {ajena}")
    if not simular and not estado["habia_seccion"]:
        # Antes que nada: mientras Meta siga siendo nuestra, no se puede dar.
        llamar("unregister", SERVICIO, "_launch")
    if ajena is None:
        restaurar_vivo(estado, simular=simular)

    actual = archivo.leer(PLASMA, LANZADOR)
    if "lanzador_nuevo" in estado and ajena is None and actual is not None:
        if teclas(actual) == estado["lanzador_nuevo"]:
            informar(f"  restaurar  {TECLA} en el lanzador de Plasma ({ruta})")
            valor = poner_activas(actual, teclas(estado["lanzador"]))
            archivo.poner(PLASMA, LANZADOR, valor)
        elif teclas(actual) != teclas(estado["lanzador"]) and "vivo" not in estado:
            informar("  conservar  atajo del lanzador de Plasma (lo cambiaste después)")
    if not estado["habia_seccion"]:
        if archivo.rango(SECCION) is not None:
            informar(f"  quitar     {TECLA} del menú de Caparazón ({ruta})")
        archivo.quitar(SECCION)
    elif archivo.leer(SECCION, "_launch") == TECLA and estado["seccion"] is not None:
        archivo.poner(SECCION, "_launch", estado["seccion"])
    if not ruta.exists():
        return 0
    entrada = respaldo.datos["entradas"].get(str(ruta), {})
    copia = respaldo.carpeta / entrada["copia"] if "copia" in entrada else None
    final = contenido_final(ruta, copia, estado, archivo)
    if copia is not None and final != copia.read_bytes():
        informar(
            f"  conservar  {ruta} (tus cambios posteriores; queda copia del original)"
        )
    if not simular:
        restaurar_archivo(ruta, copia, final)
    return 0


def main() -> int:
    """``atajos.py {aplicar|restaurar} --archivo F --carpeta D [--simular]``"""
    for flujo in (sys.stdout, sys.stderr):
        flujo.reconfigure(errors="surrogateescape")
    analizador = argparse.ArgumentParser(description="Atajo Meta de Caparazón")
    analizador.add_argument("orden", choices=("aplicar", "restaurar"))
    analizador.add_argument("--archivo", type=Path, required=True)
    analizador.add_argument("--carpeta", type=Path, required=True)
    analizador.add_argument("--simular", action="store_true")
    opciones = analizador.parse_args()
    if not opciones.simular:
        try:
            tomar_cerrojo()
        except OcupadoError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return OCUPADO
    if es_especial(opciones.archivo.resolve()):
        # Un FIFO o un dispositivo: leerlo podría no acabar nunca.
        informar(f"AVISO: {opciones.archivo} no es un archivo normal; no se toca.")
        return 0
    orden = aplicar if opciones.orden == "aplicar" else restaurar
    return orden(opciones.archivo, opciones.carpeta, simular=opciones.simular)


if __name__ == "__main__":
    raise SystemExit(main())
