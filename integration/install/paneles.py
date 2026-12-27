#!/usr/bin/env python3
"""Quita los paneles de Plasma mientras se usa Caparazón, y los devuelve.

Se paran plasmashell, se edita su configuración y se vuelve a arrancar. La otra
vía, ``org.kde.PlasmaShell.evaluateScript``, no serviría para devolverlos como
estaban: crea paneles nuevos con otros identificadores, y ni la pantalla ni el
modo flotante ni lo que hay dentro de la bandeja pasan por
``loadSerializedLayout``. En marcha tampoco se puede editar: plasmashell tiene
los archivos en memoria y los reescribe al salir.

Sólo se tocan los grupos de los paneles. El resto (fondo, widgets del
escritorio y lo que el usuario cambie después) se queda byte a byte. Si al
volver hay un identificador ya usado, el panel recibe otro libre.

Mientras se edita, plasmashell no puede volver: enmascarar la unidad lo dejaría
bloqueado si este programa muriera, así que se comprueba que no hay ninguno justo
antes de cada escritura y después de la última, y si lo hay se repite todo.

El escritorio no se queda sin plasmashell: si no arranca con el cambio, se
deshace; y si este programa muere con plasmashell parado, lo arranca un
temporizador de systemd.

Lo guardado está en el manifiesto del respaldo y, por si se daña, en
``paneles/guardado.json``, junto a una copia de este programa, que sirve sin el
repositorio: ``python3 .../backup/paneles/paneles.py devolver``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from respaldo import (  # noqa: E402
    DUDOSO,
    OCUPADO,
    CambioAjenoError,
    ManifiestoDanadoError,
    OcupadoError,
    Respaldo,
    borrar,
    es_especial,
    escribir,
    informar,
    leer_manifiesto,
    suma,
    tomar_cerrojo,
)

UNIDAD = "plasma-plasmashell.service"
SHELL = "caparazon-shell.service"
VIGILANTE = "caparazon-plasmashell"
SEGUNDOS_ESTABLE = float(os.environ.get("CAPARAZON_SEGUNDOS_ESTABLE", "5"))
SEGUNDOS_PARADA = 45.0
SEGUNDOS_RESCATE = float(os.environ.get("CAPARAZON_SEGUNDOS_RESCATE", "120"))
# Valores de Plasma::Types que se guardan en `formfactor` y `location`.
FORMAS = {"2", "3"}
BORDES = {"3": "arriba", "4": "abajo", "5": "a la izquierda", "6": "a la derecha"}
MARCA = ("Caparazon",)
TEXTO_MARCA = "[Caparazon]\npanelesDePlasma=guardados por install.sh\n\n"
INTENTOS = 5
BANDEJA = "org.kde.plasma.private.systemtray"

Bloque = tuple[tuple[str, ...], str]


class PlasmaError(RuntimeError):
    """No se ha podido parar o arrancar plasmashell."""


# --- archivos de configuración -----------------------------------------------


def bloques(texto: str) -> list[Bloque]:
    """Divide un archivo de KConfig en grupos; al unirlos sale el mismo texto."""
    partes = re.split(r"(?m)^(?=\[)", texto)
    return [
        (tuple(re.findall(r"\[([^\]]*)\]", parte.partition("\n")[0])), parte)
        if parte.startswith("[")
        else ((), parte)
        for parte in partes
        if parte
    ]


def clave(texto: str, nombre: str) -> str:
    """Valor de una clave dentro de un grupo, o vacío."""
    hallada = re.search(rf"(?m)^{re.escape(nombre)}=(.*)$", texto)
    return hallada.group(1).strip() if hallada else ""


def contenedor(grupo: tuple[str, ...]) -> str | None:
    """Identificador del contenedor al que pertenece un grupo."""
    return grupo[1] if len(grupo) > 1 and grupo[0] == "Containments" else None


def widgets(grupo: tuple[str, ...]) -> list[str]:
    """Widgets que nombra un grupo; los de la bandeja van uno dentro de otro."""
    return [
        identificador
        for marca, identificador in zip(grupo[2:], grupo[3:], strict=False)
        if marca == "Applets" and identificador.isdigit()
    ]


def identificadores(texto: str) -> set[int]:
    """Los ya usados: contenedores y widgets comparten numeración."""
    usados = set()
    for grupo, _ in bloques(texto):
        if contenedor(grupo) is not None:
            usados |= {int(uno) for uno in [grupo[1], *widgets(grupo)] if uno.isdigit()}
    return usados


def paneles(texto: str) -> dict[str, str]:
    """Paneles que hay, con su descripción."""
    hallados = {}
    todos = bloques(texto)
    for grupo, cuerpo in todos:
        if (
            len(grupo) == 2
            and contenedor(grupo) is not None
            and clave(cuerpo, "formfactor") in FORMAS
            and clave(cuerpo, "location") in BORDES
            and clave(cuerpo, "plugin") != BANDEJA
        ):
            dentro = {
                otro[3]
                for otro, _ in todos
                if otro[:3] == (*grupo, "Applets") and len(otro) > 3
            }
            hallados[grupo[1]] = (
                f"panel {BORDES[clave(cuerpo, 'location')]} de la pantalla "
                f"{clave(cuerpo, 'lastScreen') or '0'} ({len(dentro)} widgets)"
            )
    return hallados


def separar(
    appletsrc: str, plasmashellrc: str
) -> tuple[dict[str, str], dict[str, str]]:
    """Parte los dos archivos en lo que es de los paneles y lo que no."""
    suyos = set(paneles(appletsrc))
    # En versiones anteriores la bandeja es otro contenedor, al que apunta su
    # widget; en las nuevas va dentro del propio panel.
    for grupo, cuerpo in bloques(appletsrc):
        if contenedor(grupo) in suyos and clave(cuerpo, "SystrayContainmentId"):
            suyos.add(clave(cuerpo, "SystrayContainmentId"))
    dentro = {
        widget
        for grupo, _ in bloques(appletsrc)
        if contenedor(grupo) in suyos
        for widget in widgets(grupo)
    }

    def es_suyo(archivo: str, grupo: tuple[str, ...]) -> bool:
        if archivo == "appletsrc":
            return contenedor(grupo) in suyos
        return (
            grupo[:1] == ("PlasmaViews",)
            and len(grupo) > 1
            and grupo[1].removeprefix("Panel ") in suyos
        ) or (grupo[:1] == ("Applets",) and len(grupo) > 1 and grupo[1] in dentro)

    quitados, quedan = {}, {}
    for archivo, texto in (("appletsrc", appletsrc), ("plasmashellrc", plasmashellrc)):
        partes = bloques(texto)
        quitados[archivo] = "".join(c for g, c in partes if es_suyo(archivo, g))
        quedan[archivo] = "".join(c for g, c in partes if not es_suyo(archivo, g))
    return quitados, quedan


def renumerar(guardado: dict[str, str], ocupados: set[int]) -> dict[str, str]:
    """Da identificadores libres a lo guardado que choque con lo que hay ahora."""
    propios = identificadores(guardado["appletsrc"])
    siguiente = max(propios | ocupados, default=0)
    cambios = {}
    for viejo in sorted(propios & ocupados):
        siguiente += 1
        cambios[str(viejo)] = str(siguiente)
    if not cambios:
        return guardado

    def nuevo(viejo: str) -> str:
        return cambios.get(viejo, viejo)

    def traducir(bloque: Bloque) -> str:
        grupo, cuerpo = bloque
        cabecera, salto, resto = cuerpo.partition("\n")
        partes = list(grupo)
        for lugar in range(1, len(partes)):
            if partes[lugar - 1] in ("Containments", "Applets"):
                partes[lugar] = nuevo(partes[lugar])
            elif partes[lugar - 1] == "PlasmaViews":
                numero = partes[lugar].removeprefix("Panel ")
                partes[lugar] = f"Panel {nuevo(numero)}"
        if partes:
            cabecera = "".join(f"[{parte}]" for parte in partes)
        resto = re.sub(
            r"(?m)^(AppletOrder|SystrayContainmentId)=(.*)$",
            lambda m: f"{m[1]}=" + re.sub(r"\d+", lambda n: nuevo(n[0]), m[2]),
            resto,
        )
        return cabecera + salto + resto

    return {
        archivo: "".join(map(traducir, bloques(texto)))
        for archivo, texto in guardado.items()
    }


def anadir(texto: str, nuevos: str) -> str:
    """Añade unos grupos al final, en lugar de los del mismo nombre."""
    nombres = {grupo for grupo, _ in bloques(nuevos)}
    actual = "".join(cuerpo for grupo, cuerpo in bloques(texto) if grupo not in nombres)
    if actual and nuevos and not actual.endswith("\n\n"):
        actual += "\n" if actual.endswith("\n") else "\n\n"
    return actual + nuevos


def marcado(texto: str) -> bool:
    """Si el archivo dice que Caparazón le quitó los paneles.

    La marca entra y sale en la misma escritura que los paneles: tras un corte
    dice qué pasó, cambie lo que cambie el usuario después. Plasma no la mira y
    la conserva, como todo grupo que no conoce.
    """
    return any(grupo == MARCA for grupo, _ in bloques(texto))


def desmarcar(texto: str) -> str:
    """El archivo sin la marca."""
    return "".join(cuerpo for grupo, cuerpo in bloques(texto) if grupo != MARCA)


def estan(guardado: dict[str, str], texto: str) -> bool:
    """Si los paneles guardados están tal cual, grupo por grupo."""
    aqui = {(grupo, cuerpo.strip()) for grupo, cuerpo in bloques(texto)}
    return all(
        (grupo, cuerpo.strip()) in aqui for grupo, cuerpo in bloques(guardado["appletsrc"])
    )


def leer(ruta: Path) -> str:
    """Texto de un archivo de configuración; vacío si no existe."""
    if es_especial(ruta.resolve()):
        raise PlasmaError(f"{ruta} no es un archivo normal")
    if not ruta.exists():
        return ""
    return ruta.read_bytes().decode("utf-8", "surrogateescape")


# --- plasmashell -------------------------------------------------------------


def systemctl(*argumentos: str) -> subprocess.CompletedProcess[str] | None:
    """``systemctl --user``; ``None`` si no está o no contesta."""
    try:
        return subprocess.run(
            ["systemctl", "--user", *argumentos],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def activa(unidad: str) -> bool:
    """Si systemd da la unidad por arrancada."""
    estado = systemctl("is-active", unidad)
    return estado is not None and estado.stdout.strip() == "active"


def procesos() -> list[int]:
    """Los plasmashell del usuario, los haya arrancado quien los haya arrancado."""
    hallados = []
    for entrada in Path("/proc").iterdir():
        if not entrada.name.isdigit():
            continue
        with contextlib.suppress(OSError):
            if (
                entrada.stat().st_uid == os.getuid()
                and (entrada / "comm").read_text().strip() == "plasmashell"
                and ") Z " not in (entrada / "stat").read_text(errors="replace")
            ):
                hallados.append(int(entrada.name))
    return hallados


def vigilar() -> None:
    """Programa el arranque de plasmashell por si este programa muere a medias.

    Sustituye al de una ejecución anterior, que saltaría en mitad de esta.
    """
    systemctl("stop", f"{VIGILANTE}.timer")
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(
            [
                "systemd-run", "--user", "--quiet", "--collect",
                f"--unit={VIGILANTE}", "--on-active=150",
                "systemctl", "--user", "start", UNIDAD,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )


def parar() -> bool:
    """Para plasmashell dejándole guardar; devuelve si estaba en marcha."""
    if not procesos():
        return False
    unidad = systemctl("cat", UNIDAD)
    if unidad is None or unidad.returncode != 0:
        raise PlasmaError(f"no existe {UNIDAD}: no se podría volver a arrancar")
    vigilar()
    systemctl("stop", UNIDAD)
    # Con SIGTERM guarda y sale. Aquí llega el arrancado a mano, sin la unidad.
    for pid in procesos():
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
    limite = time.monotonic() + SEGUNDOS_PARADA
    while procesos():
        if time.monotonic() > limite:
            raise PlasmaError("plasmashell no termina")
        time.sleep(0.05)
    return True


def arrancar() -> bool:
    """Arranca plasmashell y comprueba que se queda en marcha."""
    # Tres arranques en un minuto agotan el límite de la unidad.
    systemctl("reset-failed", UNIDAD)
    systemctl("start", UNIDAD)
    if not se_mantiene(UNIDAD) or not procesos():
        return False
    systemctl("stop", f"{VIGILANTE}.timer")
    return True


def se_mantiene(unidad: str) -> bool:
    """Si la unidad sigue activa un rato sin haberse reiniciado."""
    limite = time.monotonic() + SEGUNDOS_ESTABLE
    visto = None
    while True:
        estado = systemctl("show", "-p", "ActiveState,MainPID,NRestarts", unidad)
        if estado is None or "ActiveState=active" not in estado.stdout.split():
            return False
        if visto is not None and estado.stdout != visto:
            return False
        visto = estado.stdout
        if time.monotonic() > limite:
            return True
        time.sleep(min(0.25, SEGUNDOS_ESTABLE))


# --- órdenes -----------------------------------------------------------------


class Paneles:
    """Lo guardado de los paneles y los dos archivos en que viven."""

    def __init__(self, carpeta: Path, copia: Path | None = None) -> None:
        self.carpeta = carpeta
        self.aparte = carpeta / "paneles"
        # Con el manifiesto dañado, o desde una copia, sólo cuenta el archivo.
        self.suelto = copia is not None
        self.corria = False
        self.nuevos: set[str] = set()
        self.dudoso = False
        self.estado: dict | None = None
        if copia is not None:
            # Relativa a donde está el programa, que es lo que imprime.
            self.estado = leer_manifiesto(self.aparte / copia)
            # Que mire si están de verdad, sin fiarse de que ya volvieron.
            self.estado["fase"] = "quitados"
        else:
            try:
                self.estado = Respaldo(carpeta).datos.get("paneles")
            except ManifiestoDanadoError:
                self.suelto = True
                guardado = self.aparte / "guardado.json"
                if guardado.is_file():
                    self.estado = leer_manifiesto(guardado)
        if self.estado is not None and self.estado["fase"] == "devueltos":
            self.estado = None
        configuracion = Path(
            os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        )
        self.rutas = {
            "appletsrc": configuracion / "plasma-org.kde.plasma.desktop-appletsrc",
            "plasmashellrc": configuracion / "plasmashellrc",
        }
        if self.estado is not None:
            self.rutas = {
                archivo: Path(ruta) for archivo, ruta in self.estado["rutas"].items()
            }

    def leer(self) -> dict[str, str]:
        """Los dos archivos tal como están."""
        return {archivo: leer(ruta) for archivo, ruta in self.rutas.items()}

    def escribir(self, ahora: dict[str, str], textos: dict[str, str]) -> bool:
        """Sustituye los dos archivos; ``False`` si alguien se ha metido en medio.

        Vale sólo si nadie los ha tocado desde ``ahora`` y si al acabar no hay
        ningún plasmashell: el que arranque después ya lee lo nuevo.
        """
        for archivo, texto in textos.items():
            ruta = self.rutas[archivo]
            if texto == ahora[archivo]:
                continue

            def intacto(archivo: str = archivo, ruta: Path = ruta) -> bool:
                return not procesos() and leer(ruta) == ahora[archivo]

            modo = None if ruta.exists() else 0o600
            try:
                escribir(ruta, texto.encode("utf-8", "surrogateescape"), modo, intacto)
            except CambioAjenoError:
                return False
        return not procesos() and self.leer() == ahora | textos

    def apuntar(self, fase: str, guardado: dict[str, str], *, corria: bool) -> None:
        """Guarda por dónde va: antes de cada cambio, en los dos sitios."""
        self.estado = {
            "fase": fase,
            "rutas": {archivo: str(ruta) for archivo, ruta in self.rutas.items()},
            "guardado": guardado,
            # Para volver a arrancar plasmashell si un corte lo deja parado.
            "corria": corria,
        }
        if fase != "devueltos":
            self.aparte.mkdir(mode=0o700, exist_ok=True)
            for programa in ("paneles.py", "respaldo.py"):
                origen = Path(__file__).resolve().with_name(programa)
                if origen.parent != self.aparte.resolve():
                    escribir(self.aparte / programa, origen.read_bytes(), 0o600)
        if self.aparte.is_dir():
            self.archivar("guardado.json")
        if not self.suelto:
            with Respaldo.abierto(self.carpeta) as respaldo:
                if fase == "devueltos":
                    respaldo.datos.pop("paneles", None)
                else:
                    respaldo.datos["paneles"] = self.estado

    def archivar(self, nombre: str) -> None:
        """Escribe lo guardado en un archivo aparte, con su suma."""
        limpio = {c: v for c, v in self.estado.items() if c != "suma"}
        texto = json.dumps(limpio | {"suma": suma(limpio)}, indent=2) + "\n"
        escribir(self.aparte / nombre, texto.encode("ascii"), 0o600)

    def conservar(self) -> str:
        """Deja una copia con fecha de lo guardado y devuelve su nombre."""
        marca = time.strftime("%Y%m%d-%H%M%S")
        veces = len(list(self.aparte.glob("devueltos-*.json"))) + 1
        resto = f"-{DUDOSO}" if self.dudoso else ""
        nombre = f"devueltos-{marca}-{veces:03}{resto}.json"
        self.archivar(nombre)
        return nombre

    def olvidar(self, *, copia: bool = True) -> None:
        """Da los paneles por devueltos, pero deja una copia de lo guardado."""
        if self.estado is None:
            return
        if copia:
            self.conservar()
        self.apuntar("devueltos", {}, corria=False)
        if not self.suelto:
            borrar(self.aparte / "guardado.json")
            if not any(self.aparte.glob("devueltos-*.json")):
                borrar(self.aparte)
        self.estado = None

    def situacion(self, texto: str) -> str:
        """Dónde están los paneles guardados: ``fuera``, ``dentro`` o ``duda``.

        Los números no bastan para reconocerlos: Plasma los repite cuando crea
        sus paneles de fábrica.
        """
        if marcado(texto):
            return "fuera"
        actuales = set(paneles(texto))
        if estan(self.estado["guardado"], texto) or (
            self.nuevos and self.nuevos <= actuales
        ):
            return "dentro"
        # Constaban fuera, y lo que haya ahora no tiene nada que ver.
        suyos = set(paneles(self.estado["guardado"]["appletsrc"]))
        if self.estado["fase"] == "quitados" and not suyos & actuales:
            return "fuera"
        return "duda"

    def cambiar(
        self,
        editar: Callable[[dict[str, str]], dict[str, str]],
        hecho: Callable[[str], bool],
    ) -> None:
        """Aplica ``editar`` con plasmashell parado y lo vuelve a arrancar.

        ``editar`` recibe los textos y devuelve los nuevos; se repite si otro
        programa arranca plasmashell o cambia los archivos entre medias. Si no
        sale, o plasmashell no aguanta con ellos, vuelve lo que había.
        """
        previos = None
        try:
            if self.estado["corria"] and not procesos() and activa_plasma():
                self.corria = True
                vigilar()
            for _ in range(INTENTOS):
                self.corria = parar() or self.corria
                ahora = self.leer()
                if previos is None or not hecho(ahora["appletsrc"]):
                    previos = ahora
                if self.escribir(ahora, editar(ahora)):
                    break
            else:
                raise PlasmaError(
                    "otro programa arranca plasmashell o cambia su configuración"
                )
            if self.corria and not arrancar():
                raise PlasmaError("plasmashell no arranca con el cambio")
            if not hecho(self.leer()["appletsrc"]):
                raise PlasmaError("el cambio no se ha mantenido")
        except (OSError, PlasmaError) as error:
            if previos is not None:
                self._deshacer(previos)
            if self.corria and not activa(UNIDAD) and not arrancar():
                raise PlasmaError(
                    f"{error}. plasmashell sigue parado; arráncalo con:\n"
                    f"  systemctl --user start {UNIDAD}"
                ) from error
            raise PlasmaError(f"{error}. Se deja todo como estaba") from error

    def _deshacer(self, previos: dict[str, str]) -> None:
        for _ in range(INTENTOS):
            parar()
            if self.escribir(self.leer(), previos):
                return

    def quitar(self, *, simular: bool) -> None:
        """Guarda los paneles y los quita, con Caparazón ya en marcha."""
        texto = self.leer()["appletsrc"]
        if self.estado is not None:
            if self.estado["fase"] == "quitados":
                # Los que haya ahora los ha puesto el usuario después.
                if not simular:
                    self.asegurar()
                return
            if marcado(texto):
                self.apuntar("quitados", self.estado["guardado"], corria=True)
                self.asegurar()
                return
            if not simular and self.situacion(texto) == "duda":
                # Se va a guardar lo de ahora: que lo de antes no se pierda.
                self.avisar_duda()
        actuales = paneles(texto)
        if not simular and actuales and not se_mantiene(SHELL):
            raise PlasmaError(f"{SHELL} no está en marcha y no habría otra barra")
        for descripcion in actuales.values():
            informar(f"  quitar     {descripcion}")
        if not actuales:
            informar("  Plasma no tiene paneles que quitar")
        if simular or not actuales:
            return

        def editar(ahora: dict[str, str]) -> dict[str, str]:
            # plasmashell acaba de guardar: puede haber cambios de última hora.
            suyos, resto = separar(
                desmarcar(ahora["appletsrc"]), ahora["plasmashellrc"]
            )
            if marcado(ahora["appletsrc"]):
                # Segundo intento: ya se habían quitado.
                return {"plasmashellrc": resto["plasmashellrc"]}
            self.apuntar("quitando", suyos, corria=self.corria)
            return resto | {"appletsrc": anadir(resto["appletsrc"], TEXTO_MARCA)}

        # Antes de pararlo: si se corta, consta que hay que arrancarlo.
        suyos, _ = separar(desmarcar(texto), self.leer()["plasmashellrc"])
        self.apuntar("quitando", suyos, corria=bool(procesos()))
        try:
            self.cambiar(editar, marcado)
        except PlasmaError:
            ahora = self.leer()["appletsrc"]
            if not marcado(ahora):
                self.olvidar(copia=not estan(self.estado["guardado"], ahora))
            raise
        self.apuntar("quitados", self.estado["guardado"], corria=False)
        self.asegurar()

    def asegurar(self) -> None:
        """Que haya siempre una barra: sin Caparazón, vuelven los paneles."""
        if self.estado is None or not activa_plasma():
            return
        if not se_mantiene(SHELL):
            self.devolver(simular=False)
            raise PlasmaError(
                f"{SHELL} no se mantiene en marcha: se han devuelto los paneles de "
                "Plasma. Se quitarán otra vez al reinstalar"
            )
        if self.estado["corria"]:
            if not procesos() and not arrancar():
                raise PlasmaError(
                    f"plasmashell no arranca. Prueba: systemctl --user start {UNIDAD}"
                )
            self.apuntar(self.estado["fase"], self.estado["guardado"], corria=False)

    def rescatar(self) -> None:
        """Lo que ejecuta systemd cuando falla el servicio de la shell.

        Según la versión salta con cada fallo o sólo con el último. Se espera a
        saber en qué queda, y sin sesión de Plasma no se hace nada.
        """
        limite = time.monotonic() + SEGUNDOS_RESCATE
        while time.monotonic() < limite:
            if Paneles(self.carpeta).estado is None:
                return
            if activa_plasma():
                estado = systemctl("show", "-p", "SubState", SHELL)
                if estado is not None and "SubState=failed" in estado.stdout.split():
                    break
                if se_mantiene(SHELL):
                    return
            time.sleep(min(1, SEGUNDOS_ESTABLE))
        # Una instalación en marcha puede estar arreglándolo.
        tomar_cerrojo(espera=900)
        Paneles(self.carpeta).asegurar()

    def avisar_duda(self) -> None:
        """Hay otros paneles en su sitio: se dice, y cómo añadir los guardados."""
        self.dudoso = True
        print(
            "AVISO: los paneles de Plasma que hay no son los que se guardaron. No se\n"
            "       tocan. Los guardados siguen en una copia; para añadirlos:\n"
            f"  {self.orden_manual()} --copia {self.conservar()} --forzar",
            file=sys.stderr,
            flush=True,
        )

    def devolver(self, *, simular: bool, forzar: bool = False) -> None:
        """Pone de nuevo los paneles guardados junto a lo que haya ahora."""
        if self.estado is None:
            return
        for descripcion in paneles(self.estado["guardado"]["appletsrc"]).values():
            informar(f"  devolver   {descripcion}")
        if simular:
            return

        def editar(ahora: dict[str, str]) -> dict[str, str]:
            guardado = self.estado["guardado"]
            situacion = self.situacion(ahora["appletsrc"])
            self.dudoso = situacion == "duda" and not forzar
            if self.dudoso:
                return {}
            if situacion == "dentro":
                # A lo sumo, plasmashell olvidó su tamaño y su borde.
                return {"plasmashellrc": self._completar(ahora)}
            texto = desmarcar(ahora["appletsrc"])
            nuevos = renumerar(guardado, identificadores(texto))
            self.nuevos = set(paneles(nuevos["appletsrc"]))
            self.apuntar("devolviendo", nuevos, corria=self.corria)
            # El que decide si están va el último.
            return {
                "plasmashellrc": anadir(ahora["plasmashellrc"], nuevos["plasmashellrc"]),
                "appletsrc": anadir(texto, nuevos["appletsrc"]),
            }

        def hecho(texto: str) -> bool:
            return not marcado(texto) and self.nuevos <= set(paneles(texto))

        self.apuntar(
            self.estado["fase"],
            self.estado["guardado"],
            corria=bool(procesos()) or self.estado["corria"],
        )
        self.cambiar(editar, hecho)
        if self.dudoso:
            self.avisar_duda()
        self.olvidar(copia=not self.dudoso)

    def _completar(self, ahora: dict[str, str]) -> str:
        """``plasmashellrc`` con los grupos que falten de los paneles que hay."""
        hay = {grupo[:2] for grupo, _ in bloques(ahora["plasmashellrc"])}
        vivos = {f"Panel {numero}" for numero in paneles(ahora["appletsrc"])}
        faltan = "".join(
            cuerpo
            for grupo, cuerpo in bloques(self.estado["guardado"]["plasmashellrc"])
            if grupo[1] in vivos and grupo[:2] not in hay
        )
        return anadir(ahora["plasmashellrc"], faltan)

    def recordar_con(self) -> None:
        """Apunta que se quieren los paneles, para que actualizar no los quite."""
        ruta = self.rutas["appletsrc"].parent / "caparazon" / "install.conf"
        texto = leer(ruta)
        nuevo = re.sub(r"(?m)^panel=sin$", "panel=con", texto)
        if texto and not re.search(r"(?m)^panel=", texto):
            # De una versión que aún no lo apuntaba: sin ella, se quitarían.
            nuevo = texto.rstrip("\n") + "\npanel=con\n"
        if nuevo == texto:
            return
        escribir(ruta, nuevo.encode("utf-8", "surrogateescape"))
        if not self.suelto:
            with Respaldo.abierto(self.carpeta) as respaldo:
                respaldo.resellar(ruta)

    def orden_manual(self) -> str:
        """Lo que hay que ejecutar para devolverlos a mano."""
        return f"python3 -B {shlex.quote(str(self.aparte / 'paneles.py'))} devolver"


def activa_plasma() -> bool:
    """Si la sesión actual es de Plasma: en otra no se arranca plasmashell."""
    return activa("plasma-core.target")


def recuperar_avisos() -> None:
    """Reinicia plasmashell si nadie atiende las notificaciones.

    Volvió con los paneles mientras las tenía Caparazón, y sólo las pide al
    arrancar.
    """
    try:
        respuesta = subprocess.run(
            [
                "gdbus", "call", "--session", "--timeout", "5",
                "--dest", "org.freedesktop.DBus",
                "--object-path", "/org/freedesktop/DBus",
                "--method", "org.freedesktop.DBus.NameHasOwner",
                "org.freedesktop.Notifications",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return
    if "false" in respuesta.stdout and parar() and not arrancar():
        raise PlasmaError(
            f"plasmashell no arranca. Prueba: systemctl --user start {UNIDAD}"
        )


def main() -> int:
    """``paneles.py {hay|quitar|devolver|...} [--simular]``"""
    for flujo in (sys.stdout, sys.stderr):
        flujo.reconfigure(errors="surrogateescape")
    analizador = argparse.ArgumentParser(description="Paneles de Plasma")
    analizador.add_argument(
        "orden",
        choices=(
            "hay", "quitar", "devolver", "olvidar", "avisos", "asegurar", "rescatar",
        ),
    )  # fmt: skip
    analizador.add_argument(
        "--carpeta", type=Path, default=Path(__file__).resolve().parent.parent
    )
    analizador.add_argument("--simular", action="store_true")
    # Devuelve los de una copia anterior, aunque consten como devueltos.
    analizador.add_argument("--copia", type=Path)
    # Los añade aunque haya otros paneles con sus mismos números.
    analizador.add_argument("--forzar", action="store_true")
    # Los devuelve esta vez, sin cambiar lo elegido para las actualizaciones.
    analizador.add_argument("--sin-recordar", action="store_true")
    opciones = analizador.parse_args()
    # Ni un Ctrl+C ni cerrar la terminal pueden dejar plasmashell parado.
    for numero in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGPIPE):
        signal.signal(numero, signal.SIG_IGN)
    try:
        if opciones.orden not in ("hay", "rescatar") and not opciones.simular:
            tomar_cerrojo()
        guardados = Paneles(opciones.carpeta, opciones.copia)
        match opciones.orden:
            case "hay":
                return 0 if guardados.estado is not None else 1
            case "quitar":
                guardados.quitar(simular=opciones.simular)
                if guardados.estado is not None and not opciones.simular:
                    informar("Para devolver los paneles de Plasma a mano:")
                    informar(f"  {guardados.orden_manual()}")
            case "asegurar":
                guardados.asegurar()
            case "rescatar":
                guardados.rescatar()
            case "devolver":
                if not opciones.simular and not opciones.sin_recordar:
                    guardados.recordar_con()
                guardados.devolver(simular=opciones.simular, forzar=opciones.forzar)
            case "olvidar":
                guardados.olvidar()
            case "avisos":
                recuperar_avisos()
    except OcupadoError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return OCUPADO
    except (OSError, PlasmaError, ManifiestoDanadoError) as error:
        with contextlib.suppress(OSError):
            print(f"ERROR: paneles de Plasma: {error}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
