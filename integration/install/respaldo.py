#!/usr/bin/env python3
"""Copia de seguridad de lo que toca install.sh, para poder deshacerlo.

Antes de cambiar nada, el instalador apunta aquí cada ruta que va a tocar y
guarda su original **una sola vez**: las actualizaciones posteriores no pisan
esa copia. ``desinstalar`` sólo toca lo que hay en el manifiesto, y devuelve
cada ruta a su estado inicial según su clase:

  propio   lo escribe Caparazón entero: se borra y vuelve el original, si
           había. Lo que el usuario editara o añadiera dentro se aparta
  cache    igual, pero su contenido cambia solo: no se aparta nada
  motor    como cache, pero al actualizar no se toca: si es un enlace, se usa
  salida   lo genera el motor de tema para otra app: vuelve el original salvo
           que alguien lo haya cambiado después
  fusion   archivo del usuario donde el motor mezcla colores: igual, y si el
           usuario lo editó entre medias se respeta su versión
  usuario  configuración que pasa a ser del usuario (niri): sólo se restaura
           lo que ya existía y nadie ha tocado desde entonces
  copia    sólo se guarda la copia; nunca se restaura sola
  atajos   como copia, pero de deshacer los cambios se encarga atajos.py
  datos    ajustes que la shell guarda del usuario: se conservan salvo que
           pida ``--purgar``, y nunca se borran si ya existían antes
  modo     sólo se le cambian los permisos

Todo está pensado para que un corte en cualquier punto se arregle repitiendo:
el manifiesto se escribe antes que los cambios, no se modifica mientras se
restaura, y las copias se borran después de darlo todo por restaurado con un
único cambio de nombre. El manifiesto se guarda dos veces, cada una con su suma
de comprobación: si una se daña se usa la otra, y si se dañan las dos queda
``recuperar.sh``, un índice legible que devuelve los originales sin él.

Sólo se abren archivos normales: leer un FIFO, un socket o un dispositivo puede
bloquear para siempre. De ésos se guarda el propio nodo, y los que crea la shell
en marcha dentro de lo nuestro (el FIFO de cava, por ejemplo) se borran sin más.

Lo usan install.sh y la capa accent_caparazon.py. Sólo biblioteca estándar.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import stat
import sys
import time
from collections.abc import Callable, Container, Iterator
from pathlib import Path

CLASES = (
    "propio", "cache", "motor", "salida", "fusion", "usuario", "copia", "atajos", "modo",
    "datos",
)
NUESTRAS = ("propio", "cache", "motor")
CON_HUELLA = ("salida", "fusion", "usuario")
# Donde está el respaldo mientras se crean o se quitan sus carpetas.
TRANSITO = ".caparazon-respaldo-en-transito"
# Código de salida si otra ejecución tiene el cerrojo (EX_TEMPFAIL).
OCUPADO = 75
# Fin del nombre de una copia de los paneles que no consta que hayan vuelto.
DUDOSO = "sin-comprobar"


def huella(ruta: Path) -> str | None:
    """SHA-256 del contenido, o ``None`` si no hay un archivo normal que leer."""
    if not ruta.is_file():
        return None
    try:
        return hashlib.sha256(ruta.read_bytes()).hexdigest()
    except OSError:
        return None


def informar(texto: str) -> None:
    """Cuenta un paso al momento; si ya no hay quien lo lea, no se detiene."""
    try:
        print(texto, flush=True)
    except OSError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


CABECERA_RECUPERAR = """\
#!/bin/sh
# Índice del respaldo de Caparazón, por si se dañan los manifiestos.
# Cada entrada: copia | clase, qué había antes de instalar | ruta original
# Nada se borra: lo que haya ahora en cada ruta va a la carpeta "apartado".
R=$(cd "$(dirname "$0")" && pwd) || exit 1
# Que no coincida con el instalador ni con otra recuperación.
exec 9<"$HOME"
flock -n -E 75 9
case $? in
    0) ;;
    75)
        echo "Hay otra ejecución de Caparazón en marcha: espera a que termine." >&2
        exit 75
        ;;
    *) echo "AVISO: sin cerrojo; no ejecutes a la vez el instalador." >&2 ;;
esac
export CAPARAZON_CERROJO=9
fallo=0
elige() {
    mkdir -p "$R/apartado"
    destino="$R/apartado/$1"
    while [ -e "$destino" ] || [ -L "$destino" ]; do destino="$destino+"; done
}
aparta() {
    [ -e "$1" ] || [ -L "$1" ] || return 0
    elige "$2"
    mv -- "$1" "$destino" || { fallo=1; return 1; }
}
copia() {
    [ -e "$R/$1" ] || { echo "Falta la copia $1 de $2" >&2; fallo=1; return 1; }
    aparta "$2" "$3" && mkdir -p "$(dirname "$2")" && cp -a -- "$R/$1" "$2" || fallo=1
}
enlaza() {
    aparta "$2" "$3" && mkdir -p "$(dirname "$2")" && ln -s -- "$1" "$2" || fallo=1
}
rellena() {
    # El archivo al que apunta un enlace: antes se guarda lo que tenga.
    [ -f "$R/$1" ] || { echo "Falta la copia $1 de $2" >&2; fallo=1; return 1; }
    if [ -e "$2" ]; then
        # Leer un FIFO o un dispositivo puede no acabar nunca.
        [ -f "$2" ] || { echo "No es un archivo normal: $2" >&2; fallo=1; return 1; }
        elige "$3"
        cp -pL -- "$2" "$destino" || { fallo=1; return 1; }
    fi
    cat -- "$R/$1" > "$2" && chmod --reference="$R/$1" -- "$2" \\
        && touch -r "$R/$1" -- "$2" || fallo=1
}
# Los paneles de Plasma, si se quitaron: antes que nada, para no quedarse sin
# barra. No se restaura el archivo entero, que tiene también el fondo.
if [ -f "$R/paneles/paneles.py" ]; then
    python3 -B "$R/paneles/paneles.py" devolver --carpeta "$R" || fallo=1
fi
"""


class ManifiestoDanadoError(ValueError):
    """El manifiesto de un respaldo no se puede interpretar."""


def suma(datos: dict) -> str:
    """Suma de comprobación de un manifiesto, sin contar la que ya lleve."""
    resto = {clave: valor for clave, valor in datos.items() if clave != "suma"}
    return hashlib.sha256(json.dumps(resto, sort_keys=True).encode()).hexdigest()


def leer_manifiesto(manifiesto: Path) -> dict:
    """Lee un manifiesto y comprueba que está entero."""
    try:
        datos = json.loads(manifiesto.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ManifiestoDanadoError(manifiesto) from error
    if not isinstance(datos, dict) or datos.get("suma") != suma(datos):
        raise ManifiestoDanadoError(manifiesto)
    return datos


def sincronizar(ruta: Path) -> None:
    """Espera a que ``ruta``, con todo lo que contenga, esté en el disco."""
    if ruta.is_symlink():
        return
    if ruta.is_dir():
        with contextlib.suppress(FileNotFoundError):
            for hijo in ruta.iterdir():
                sincronizar(hijo)
    sincronizar_nodo(ruta)


def sincronizar_nodo(ruta: Path) -> None:
    """``fsync`` de un archivo o de la lista de nombres de una carpeta."""
    if not (ruta.is_file() or ruta.is_dir()):
        return
    try:
        descriptor = os.open(ruta, os.O_RDONLY)
    except FileNotFoundError:
        return
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class OcupadoError(OSError):
    """Hay otra ejecución que está cambiando la instalación."""


# Sigue abierto hasta que acaba el proceso: el núcleo lo suelta aunque lo maten.
_cerrojo: list[int] = []


def tomar_cerrojo(*, espera: float = 0, avisar: bool = False) -> None:
    """Impide que dos ejecuciones cambien la instalación a la vez.

    Es un ``flock`` sobre la propia carpeta HOME: ni deja rastro ni depende del
    respaldo, que cambia de nombre. install.sh lo pasa a sus pasos en el
    descriptor que dice ``CAPARAZON_CERROJO``; los demás programas no lo heredan,
    porque Python cierra los suyos al lanzarlos.
    """
    if _cerrojo:
        return
    casa = Path.home()
    heredado = True
    try:
        descriptor = int(os.environ.get("CAPARAZON_CERROJO", ""))
        if not os.path.samestat(os.fstat(descriptor), casa.stat()):
            raise ValueError
    except (ValueError, OSError):
        descriptor = os.open(casa, os.O_RDONLY)
        heredado = False
    limite = time.monotonic() + espera
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() < limite:
                time.sleep(0.5)
                continue
            raise OcupadoError(
                "ya hay otra ejecución de Caparazón (instalar, desinstalar, "
                "actualizar o paneles). No se ha cambiado nada; espera a que "
                "termine y repite."
            ) from None
        except OSError as error:
            # Algunos sistemas de archivos en red no lo admiten. No es que esté
            # ocupado: se sigue, y lo dice sólo el primer programa.
            if avisar or not heredado:
                print(f"AVISO: sin cerrojo en {casa}: {error}", file=sys.stderr)
        _cerrojo.append(descriptor)
        return


class CambioAjenoError(OSError):
    """El archivo ha cambiado justo antes de sustituirlo."""


def existe(ruta: Path) -> bool:
    """Como ``exists`` pero cuenta también los enlaces rotos."""
    return ruta.is_symlink() or ruta.exists()


def borrar(ruta: Path) -> None:
    """Borra un archivo, un enlace o una carpeta; si no está, no falla.

    Insiste si alguien crea o quita archivos dentro mientras se vacía.
    """
    limite = time.monotonic() + 2
    while existe(ruta):
        try:
            if ruta.is_dir() and not ruta.is_symlink():
                shutil.rmtree(ruta)
            else:
                ruta.unlink()
        except OSError as error:
            if (
                error.errno not in (errno.ENOENT, errno.ENOTEMPTY)
                or time.monotonic() > limite
            ):
                raise


def recorrer(carpeta: Path) -> Iterator[Path]:
    """Todo lo que hay dentro, sin seguir enlaces ni fallar si algo desaparece."""
    for base, carpetas, archivos in os.walk(carpeta):
        for nombre in carpetas + archivos:
            yield Path(base, nombre)


def es_especial(ruta: Path) -> bool:
    """FIFO, socket o dispositivo, sin contar los enlaces a uno."""
    return existe(ruta) and not (ruta.is_symlink() or ruta.is_file() or ruta.is_dir())


def copiar(origen: Path, destino: Path) -> None:
    """Copia ``origen`` sin seguir enlaces ni abrir más que archivos normales.

    Lo que desaparezca de dentro de una carpeta mientras se copia se omite.
    """
    estado = origen.lstat()
    if stat.S_ISDIR(estado.st_mode):
        destino.mkdir(mode=0o700)
        for nombre in os.listdir(origen):
            with contextlib.suppress(FileNotFoundError):
                copiar(origen / nombre, destino / nombre)
        shutil.copystat(origen, destino)
    elif stat.S_ISREG(estado.st_mode) or stat.S_ISLNK(estado.st_mode):
        shutil.copy2(origen, destino, follow_symlinks=False)
    else:
        try:
            # El mismo nodo: si hay un servidor escuchando, sigue accesible.
            os.link(origen, destino, follow_symlinks=False)
        except FileNotFoundError:
            raise
        except OSError:
            os.mknod(destino, estado.st_mode, estado.st_rdev)
            shutil.copystat(origen, destino)


def vecino(ruta: Path, marca: str) -> Path:
    """Nombre temporal junto a ``ruta``; fijo, para poder limpiarlo después."""
    return ruta.with_name(f".{ruta.name}.caparazon-{marca}")


def escribir(
    ruta: Path,
    contenido: bytes,
    modo: int | None = None,
    intacto: Callable[[], bool] | None = None,
) -> None:
    """Escritura atómica que respeta los enlaces y los permisos.

    ``intacto`` se consulta en el último momento: si dice que no, no se escribe.
    """
    destino = ruta.resolve() if ruta.is_symlink() else ruta
    destino.parent.mkdir(parents=True, exist_ok=True)
    if modo is None and destino.exists():
        modo = stat.S_IMODE(destino.stat().st_mode)
    temporal = vecino(destino, "tmp")
    borrar(temporal)
    temporal.write_bytes(contenido)
    if modo is not None:
        temporal.chmod(modo)
    sincronizar_nodo(temporal)
    if intacto is not None and not intacto():
        borrar(temporal)
        raise CambioAjenoError(f"{ruta} está cambiando")
    temporal.replace(destino)
    sincronizar_nodo(destino.parent)


def reponer(ruta: Path, copia: Path | None, enlace: str | None) -> None:
    """Pone en ``ruta`` una copia o un enlace, sin estados intermedios."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo, viejo = vecino(ruta, "nuevo"), vecino(ruta, "viejo")
    borrar(nuevo)
    if enlace is not None:
        nuevo.symlink_to(enlace)
    elif copia is not None:
        copiar(copia, nuevo)
    # En el disco antes de que `cerrar` borre las copias.
    sincronizar(nuevo)
    if existe(ruta):
        borrar(viejo)
        # Con una carpeta por medio no se puede sustituir de un golpe.
        if any(nodo.is_dir() and not nodo.is_symlink() for nodo in (ruta, nuevo)):
            ruta.rename(viejo)
    nuevo.replace(ruta)
    sincronizar_nodo(ruta.parent)
    borrar(viejo)


def temporales(ruta: Path) -> set[Path]:
    """Restos que un corte puede dejar junto a ``ruta``.

    Sólo nombres con la marca de Caparazón: los nuestros y los que la capa
    accent_caparazon.py hace usar al motor.
    """
    if not ruta.parent.is_dir():
        return set()
    fijos = {vecino(ruta, marca).name for marca in ("tmp", "nuevo", "viejo")}
    fijos.add(f".{ruta.stem}.caparazon-staging{ruta.suffix}")
    motor = re.compile(rf"\.{re.escape(ruta.name)}\.caparazon-motor-\w{{8}}\.tmp")
    return {
        hermano
        for hermano in ruta.parent.iterdir()
        if hermano.name in fijos or motor.fullmatch(hermano.name)
    }


def arbol(ruta: Path) -> dict[str, tuple[str, int, str]]:
    """Todo lo que hay en ``ruta``: tipo, permisos y contenido o destino."""

    def describir(nodo: Path) -> tuple[str, int, str]:
        estado = nodo.lstat()
        modo = stat.S_IMODE(estado.st_mode)
        if stat.S_ISLNK(estado.st_mode):
            return "enlace", 0, os.readlink(nodo)
        if stat.S_ISDIR(estado.st_mode):
            return "carpeta", modo, ""
        if stat.S_ISREG(estado.st_mode):
            return "archivo", modo, huella(nodo) or ""
        return "especial", modo, f"{stat.S_IFMT(estado.st_mode):o} {estado.st_rdev}"

    nodos = {}
    dentro = [] if ruta.is_symlink() else recorrer(ruta)
    for nodo in itertools.chain([ruta], dentro):
        # Puede haber desaparecido desde que se listó.
        with contextlib.suppress(FileNotFoundError):
            nodos[str(nodo.relative_to(ruta))] = describir(nodo)
    return nodos


def enlace_nuestro(ruta: Path) -> bool:
    """Los únicos enlaces que crea Caparazón.

    Los de systemd, la caché XDG y las carpetas de audio que ve cava
    (``modules/music/spectrumfeed.py``).
    """
    destino, carpeta = Path(os.readlink(ruta)), ruta.parent.name
    return destino == Path.home() / ".cache" / "caparazon" or (
        destino.name == ruta.name
        and (carpeta.endswith(".wants") or carpeta == "cava-config")
    )


def contenido(ruta: Path) -> dict[str, str]:
    """Archivos y enlaces de ``ruta`` que cuentan como contenido.

    Los especiales no: no guardan nada, y en lo nuestro los crea la shell.
    """
    return {
        nombre: f"{tipo}:{valor}"
        for nombre, (tipo, _, valor) in arbol(ruta).items()
        if tipo not in ("carpeta", "especial")
        and "__pycache__" not in Path(nombre).parts
    }


def expandir(patron: Path) -> list[Path]:
    """Expande los comodines de carpeta y deja literal lo que sigue detrás.

    ``~/.zen/*.Default*/user.js`` da una ruta por perfil, exista o no el
    ``user.js``: así también queda apuntado que no existía.
    """
    rutas = [Path(patron.anchor)]
    for parte in patron.parts[1:]:
        if "*" in parte:
            rutas = [
                hija
                for ruta in rutas
                if ruta.is_dir()
                for hija in sorted(ruta.glob(parte))
                if hija.is_dir()
            ]
        else:
            rutas = [ruta / parte for ruta in rutas]
    return rutas


def leer_tabla(tabla: Path, entorno: dict[str, str]) -> list[tuple[str, Path]]:
    """Lee rutas-apps.txt y devuelve las rutas concretas de esta máquina."""
    casa = Path(entorno["HOME"])
    bases = {
        "~": casa,
        "$CONFIG": Path(entorno.get("XDG_CONFIG_HOME") or casa / ".config"),
        "$DATA": Path(entorno.get("XDG_DATA_HOME") or casa / ".local/share"),
    }
    objetivos: list[tuple[str, Path]] = []
    for linea in tabla.read_text(encoding="utf-8").splitlines():
        clase, _, patron = linea.strip().partition(" ")
        if clase not in CLASES:
            continue
        base, _, resto = patron.strip().partition("/")
        objetivos += [(clase, ruta) for ruta in expandir(bases[base] / resto)]
    return objetivos


class Respaldo:
    """Manifiesto y copias de una instalación."""

    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta
        # Se escriben en este orden y siempre antes del cambio que anuncian: si
        # un corte los deja distintos, el más nuevo sólo apunta algo de más.
        self.manifiestos = (carpeta / "manifest.json", carpeta / "manifest.copia.json")
        self.danados: list[Path] = []
        self.fallos = 0
        self.datos: dict = {
            "version": 2,
            "serie": 0,
            # preparado: nada cambiado aún; incompleto: a medias; completo.
            "estado": "preparado",
            "entradas": {},
            "carpetas": [],
            "servicios": {},
        }
        validos = []
        for manifiesto in self.manifiestos:
            if manifiesto.is_file():
                try:
                    validos.append(leer_manifiesto(manifiesto))
                except ManifiestoDanadoError:
                    self.danados.append(manifiesto)
        if validos:
            self.datos = max(validos, key=lambda datos: datos["serie"])
        elif self.danados or self._hay_copias():
            raise ManifiestoDanadoError(carpeta)

    def _hay_copias(self) -> bool:
        """Si la carpeta tiene algo más que lo que deja un corte al crearla."""
        sin_valor = {"cerrojo", vecino(self.manifiestos[0], "tmp").name}
        return self.carpeta.is_dir() and any(
            hijo.name not in sin_valor for hijo in self.carpeta.iterdir()
        )

    def existe(self) -> bool:
        """Si hay un respaldo en la carpeta."""
        return any(manifiesto.is_file() for manifiesto in self.manifiestos)

    @classmethod
    @contextlib.contextmanager
    def abierto(cls, carpeta: Path):
        """Abre el manifiesto en exclusiva y lo escribe al salir.

        El vigilante del tema puede estar generando mientras corre el
        instalador: sin el cerrojo, uno perdería los apuntes del otro.
        """
        if not cls(carpeta).existe():
            cls._crear(carpeta)
        with (carpeta / "cerrojo").open("w") as cerrojo:
            # Donde no se admite, se sigue sin él: ya avisa tomar_cerrojo.
            with contextlib.suppress(OSError):
                fcntl.flock(cerrojo, fcntl.LOCK_EX)
            respaldo = cls(carpeta)
            respaldo.datos.pop("rematar", None)
            yield respaldo
            if respaldo.existe():
                respaldo.guardar_manifiesto()

    @classmethod
    def _crear(cls, carpeta: Path) -> None:
        """Crea el respaldo con su manifiesto ya dentro.

        Nace en una carpeta que ya existía y se mueve a su sitio: un corte deja
        siempre algo que ``terminar_pendientes`` sabe limpiar.
        """
        faltan = cls._ancestros_ausentes(carpeta)
        base = next(padre for padre in carpeta.parents if padre.exists())
        borrar(base / TRANSITO)
        # Guarda copias de configuración ajena: sólo para el usuario.
        (base / TRANSITO).mkdir(mode=0o700)
        nuevo = cls(base / TRANSITO)
        nuevo.datos["carpetas"] = faltan
        nuevo.datos["rematar"] = {"quedan": []}
        nuevo.guardar_manifiesto()
        carpeta.parent.mkdir(parents=True, exist_ok=True)
        borrar(carpeta)
        nuevo.carpeta.rename(carpeta)
        for padre in [carpeta.parent, *map(Path, faltan), base]:
            sincronizar_nodo(padre)

    def guardar_manifiesto(self) -> None:
        """Escribe los dos manifiestos, uno detrás de otro y de forma atómica."""
        self.datos["serie"] += 1
        self.datos["suma"] = suma(self.datos)
        texto = json.dumps(self.datos, indent=2) + "\n"
        for manifiesto in self.manifiestos:
            escribir(manifiesto, texto.encode("ascii"), 0o600)

    def _receta(self, clave: str, entrada: dict) -> str:
        """Qué hacer a mano con una ruta: un comentario y su orden."""
        ruta, clase, tipo = shlex.quote(clave), entrada["clase"], entrada["tipo"]
        nombre, copia = shlex.quote(entrada["nombre"]), entrada.get("copia")
        enlace = entrada.get("enlace")
        titulo = f"# {copia or '(sin copia)'} | {clase}, {tipo} | {clave}\n"
        if clase == "datos":
            return titulo + "#   ajustes de la shell: decide tú\n"
        if clase == "modo":
            permisos = f"chmod {entrada['modo']:o} {ruta}"
            return titulo + f"[ -L {ruta} ] || {permisos}\n"
        if tipo == "ausente":
            orden = f"aparta {ruta} {nombre}\n"
        elif enlace is not None:
            orden = f"enlaza {shlex.quote(enlace)} {ruta} {nombre}\n"
            if copia is not None and clase != "salida":
                orden += f"rellena {shlex.quote(copia)} {ruta} {nombre}\n"
        else:
            orden = f"copia {shlex.quote(copia)} {ruta} {nombre}\n"
        if clase == "copia" or (clase == "usuario" and tipo == "ausente"):
            # Pueden tener ya cambios del usuario que valgan más que la copia.
            orden = "".join(f"#   {linea}\n" for linea in orden.splitlines())
        return titulo + orden

    def guardar_indice(self) -> None:
        """Escribe ``recuperar.sh``: cada copia, su ruta y cómo devolverla."""
        entradas = self.datos["entradas"]
        partes = [CABECERA_RECUPERAR]
        partes += [
            f"systemctl --user disable --now {Path(clave).name}\n"
            for clave in entradas
            if clave.endswith(".service") and Path(clave).parent.name == "user"
        ]
        partes += [
            # Anclado, para no llevarse un editor que tenga abierto el script.
            f"pkill -u \"$(id -u)\" -f {shlex.quote(f'^[^ ]*(sh|python3) {patron}$')}\n"
            for clave in entradas
            for patron in [re.sub(r"[^\w/ -]", ".", clave)]
            if clave.endswith(("/caparazon-guardian.sh", "/ezku-desktops-daemon.py"))
        ]
        partes += [self._receta(*par) for par in entradas.items()]
        partes.append("# Carpetas creadas al instalar; sólo se quitan si están vacías\n")
        partes += [
            f"rmdir -- {shlex.quote(carpeta)} 2>/dev/null\n"
            for carpeta in sorted(self.datos["carpetas"], key=len, reverse=True)
        ]
        partes.append("systemctl --user daemon-reload\nexit $fallo\n")
        texto = "".join(partes).encode("utf-8", "surrogateescape")
        escribir(self.carpeta / "recuperar.sh", texto, 0o600)

    @staticmethod
    def _ancestros_ausentes(ruta: Path) -> list[str]:
        return [str(padre) for padre in ruta.parents if not padre.exists()]

    def _apuntar_carpetas(self, carpetas: list[str]) -> None:
        for carpeta in carpetas:
            if carpeta not in self.datos["carpetas"]:
                self.datos["carpetas"].append(carpeta)

    def _copia(self, entrada: dict) -> Path | None:
        return self.carpeta / entrada["copia"] if "copia" in entrada else None

    # --- instalación -------------------------------------------------------

    def guardar(self, objetivos: list[tuple[str, Path]]) -> None:
        """Apunta cada ruta y copia su original si aún no estaba apuntada."""
        entradas = self.datos["entradas"]
        for clase, ruta in objetivos:
            clave = str(ruta)
            if clave in entradas:
                continue
            numero = self.datos.get("siguiente", 0)
            self.datos["siguiente"] = numero + 1
            entrada: dict = {
                "clase": clase,
                "tipo": "ausente",
                "nombre": f"{numero:04d}-{ruta.name.lstrip('.')}",
                "temporales": sorted(map(str, temporales(ruta))),
            }
            self._apuntar_carpetas(self._ancestros_ausentes(ruta))
            if existe(ruta):
                try:
                    self._describir(ruta, entrada)
                except FileNotFoundError:
                    # Un temporal ajeno que ha desaparecido ya no es de nadie.
                    if existe(ruta):
                        raise
                    entrada.pop("enlace", None)
            entradas[clave] = entrada
        # Las copias, en el disco antes que el manifiesto que las da por buenas.
        sincronizar(self.carpeta)
        self.guardar_indice()
        self.guardar_manifiesto()

    def _describir(self, ruta: Path, entrada: dict) -> None:
        """Guarda lo que hay ahora en ``ruta``."""
        clase = entrada["clase"]
        if clase == "datos":
            entrada["tipo"] = "existia"
            return
        if clase == "modo":
            entrada["tipo"] = "existia"
            entrada["modo"] = stat.S_IMODE(ruta.stat().st_mode)
            return
        if ruta.is_symlink():
            entrada["enlace"] = os.readlink(ruta)
            # Lo nuestro sustituye al enlace, así que su destino no se toca. En
            # el resto se escribe a través de él: hace falta copiar el destino,
            # salvo que sea un FIFO o un dispositivo (/dev/null).
            if clase in NUESTRAS or not (ruta.is_file() or ruta.is_dir()):
                entrada["tipo"] = "enlace"
                return
        destino = self.carpeta / "archivos" / entrada["nombre"]
        destino.parent.mkdir(exist_ok=True)
        borrar(destino)
        copiar(ruta.resolve() if ruta.is_symlink() else ruta, destino)
        if destino.is_dir():
            entrada["tipo"] = "carpeta"
        else:
            entrada["tipo"] = "archivo" if destino.is_file() else "especial"
            entrada["huella"] = huella(destino)
        entrada["copia"] = f"archivos/{entrada['nombre']}"

    def despejar(self) -> None:
        """Deja sitio a lo nuestro: a partir de aquí, el HOME cambia.

        Quita los originales ya guardados en vez de escribir encima, y todos los
        enlaces, sean de quien sean y a cualquier profundidad: si no, se
        escribiría en el archivo al que apuntan. En lo que se vuelve a instalar
        encima, también los FIFO, donde escribir se quedaría esperando.
        """
        primera = self.datos["estado"] == "preparado"
        self.datos["estado"] = "incompleto"
        self.guardar_manifiesto()
        for clave, entrada in self.datos["entradas"].items():
            ruta = Path(clave)
            if entrada["clase"] not in NUESTRAS:
                continue
            original = entrada["tipo"] != "ausente" and self._es_original(ruta, entrada)
            self._apartar_ediciones(ruta, entrada, simular=False)
            # Lo escrito a partir de ahora ya no es lo que se publicó.
            entrada.pop("publicado", None)
            estrena = primera or original or "despejada" not in entrada
            entrada["despejada"] = True
            self.guardar_manifiesto()
            if entrada["clase"] == "motor":
                continue
            propio = entrada["clase"] == "propio"
            if ruta.is_symlink() or (propio and (estrena or es_especial(ruta))):
                borrar(ruta)
            elif ruta.is_dir():
                for hijo in list(recorrer(ruta)):
                    if hijo.is_symlink() or (propio and es_especial(hijo)):
                        borrar(hijo)

    def sellar(self) -> None:
        """Apunta lo instalado, para distinguir lo que cambie el usuario."""
        for clave, entrada in self.datos["entradas"].items():
            if entrada["clase"] == "propio":
                entrada["publicado"] = contenido(Path(clave))
        self.datos["estado"] = "completo"

    def resellar(self, ruta: Path) -> None:
        """Da por nuestro el contenido actual de una ruta ya sellada."""
        entrada = self.datos["entradas"].get(str(ruta), {})
        if "publicado" in entrada:
            entrada["publicado"] = contenido(ruta)

    def abrir_tanda(self) -> None:
        """Fotografía lo compartido con el usuario antes de que lo toque el motor."""
        self.cerrar_tanda()
        self.datos["tanda"] = {
            clave: huella(Path(clave))
            for clave, entrada in self.datos["entradas"].items()
            if entrada["clase"] in CON_HUELLA
        }

    def cerrar_tanda(self) -> None:
        """Apunta qué dejó escrito Caparazón desde ``abrir_tanda``.

        Si la tanda se cortó, lo hace quien venga después: así lo que se llegó
        a escribir no se toma por un cambio del usuario.
        """
        for clave, previa in self.datos.pop("tanda", {}).items():
            entrada = self.datos["entradas"].get(clave)
            actual = huella(Path(clave))
            if entrada is None or actual == previa:
                continue
            esperada = entrada.get("publicada", entrada.get("huella"))
            if previa != esperada and entrada["clase"] != "salida":
                entrada["editada"] = True
            entrada["publicada"] = actual

    # --- restauración ------------------------------------------------------

    def _ediciones(self, ruta: Path, entrada: dict) -> list[str]:
        """Lo que hay en ``ruta`` y no puso Caparazón."""
        actual = contenido(ruta)
        publicado = entrada.get("publicado")
        if publicado is None:
            # No consta qué se instaló, pero un enlace que no estuviera ya en el
            # original es del usuario. Los de un checkout de git son suyos.
            if entrada["clase"] == "motor" and not ruta.is_symlink():
                return []
            copia = self._copia(entrada)
            original = contenido(copia) if copia is not None else {}
            return [
                nombre
                for nombre, valor in actual.items()
                if valor.startswith("enlace:")
                and valor != original.get(nombre)
                and not enlace_nuestro(ruta / nombre)
            ]
        return [
            nombre
            for nombre, valor in actual.items()
            if publicado.get(nombre) != valor
        ]

    def _sitio_editado(self, ruta: Path, entrada: dict, nombre: str) -> Path:
        """Dónde apartar ``nombre`` sin pisar ni atravesar lo ya apartado."""
        veces = 1
        while True:
            marca = "" if veces == 1 else f"-{veces}"
            base = self.carpeta / "editados" / (entrada["nombre"] + marca)
            destino = base / nombre
            padres = [padre for padre in destino.parents if padre.is_relative_to(base)]
            # Repetir tras un corte no debe dejar dos copias iguales.
            libre = not existe(destino) or arbol(destino) == arbol(ruta / nombre)
            if libre and all(
                not padre.is_symlink() and (padre.is_dir() or not padre.exists())
                for padre in padres
            ):
                return destino
            veces += 1

    def _apartar(self, ruta: Path, entrada: dict, nombre: str) -> None:
        destino = self._sitio_editado(ruta, entrada, nombre)
        destino.parent.mkdir(parents=True, exist_ok=True)
        if not existe(destino):
            with contextlib.suppress(FileNotFoundError):
                copiar(ruta / nombre, destino)

    def apartar_enlaces(self, omitidas: Container[Path] = ()) -> None:
        """Evita que el motor escriba a través de un enlace sin copia previa.

        Lo que genera entero sustituye al enlace. Donde sólo mezcla colores se
        respeta, pero de un enlace nuevo se copia también el archivo de destino.
        Las ``omitidas`` se quedan como están: el motor no las va a escribir.
        """
        for clave, entrada in self.datos["entradas"].items():
            ruta = Path(clave)
            if entrada["clase"] not in ("salida", "fusion") or not ruta.is_symlink():
                continue
            if ruta in omitidas:
                continue
            if os.readlink(ruta) != entrada.get("enlace"):
                informar(f"  {'apartar':<10} {clave} (lo cambiaste tú)")
                self._apartar(ruta, entrada, ".")
                if entrada["clase"] == "fusion" and ruta.is_file():
                    self._apartar(ruta.resolve(), entrada, ".")
                sincronizar(self.carpeta / "editados")
                sincronizar_nodo(self.carpeta)
            if entrada["clase"] == "salida":
                ruta.unlink()

    def _apartar_ediciones(self, ruta: Path, entrada: dict, *, simular: bool) -> None:
        """Copia al respaldo lo que el usuario cambió en lo nuestro."""
        if entrada["tipo"] != "ausente" and self._es_original(ruta, entrada):
            return
        ediciones = self._ediciones(ruta, entrada)
        for nombre in ediciones:
            informar(f"  {'apartar':<10} {ruta / nombre} (lo cambiaste tú)")
            if simular:
                continue
            self._apartar(ruta, entrada, nombre)
        if ediciones and not simular:
            sincronizar(self.carpeta / "editados")
            sincronizar_nodo(self.carpeta)

    def _hay_ajenos(self, ruta: Path) -> bool:
        """Si dentro hay algo más que lo que ya se borra por su cuenta."""
        nuestras = [
            Path(clave)
            for clave, entrada in self.datos["entradas"].items()
            if entrada["clase"] in NUESTRAS
        ]
        return any(
            not any(
                hijo.is_relative_to(nuestra) or nuestra.is_relative_to(hijo)
                for nuestra in nuestras
            )
            for hijo in recorrer(ruta)
        )

    def _es_original(self, ruta: Path, entrada: dict) -> bool:
        copia = self._copia(entrada)
        if copia is None:
            return ruta.is_symlink() and os.readlink(ruta) == entrada["enlace"]
        return arbol(ruta) == arbol(copia)

    def decidir(self, clave: str, entrada: dict, *, purgar: bool) -> tuple[str, str]:
        """Qué hacer con una ruta (borrar, restaurar, dejar, conservar) y por qué."""
        ruta = Path(clave)
        clase = entrada["clase"]
        tenia = entrada["tipo"] != "ausente"
        if clase == "datos":
            if not existe(ruta) or (not tenia and not self._hay_ajenos(ruta)):
                return "dejar", ""
            if tenia:
                return "conservar", "ya existía antes de instalar"
            if purgar:
                return "borrar", ""
            return "conservar", "tus ajustes; --purgar los borra"
        if clase == "modo":
            igual = (
                not ruta.exists()
                or ruta.is_symlink()
                or stat.S_IMODE(ruta.stat().st_mode) == entrada["modo"]
            )
            return ("dejar" if igual else "restaurar"), ""
        if clase in NUESTRAS:
            if not tenia:
                return ("borrar" if existe(ruta) else "dejar"), ""
            return ("dejar" if self._es_original(ruta, entrada) else "restaurar"), ""
        if (
            clase in CON_HUELLA
            and ruta.is_symlink()
            and os.readlink(ruta) != entrada.get("enlace")
        ):
            return "conservar", "ahora es un enlace tuyo"
        actual = huella(ruta)
        if actual == entrada.get("huella"):
            # Mismo contenido; sólo falta si el motor sustituyó el enlace.
            roto = clase in CON_HUELLA and "enlace" in entrada and not ruta.is_symlink()
            return ("restaurar" if roto else "dejar"), ""
        if clase in ("copia", "atajos"):
            return "conservar", "no se restaura sola"
        if clase == "usuario" and not tenia and self.datos["estado"] == "completo":
            return "dejar", ""
        if "publicada" not in entrada:
            # Caparazón no llegó a escribirlo: el cambio es de otro.
            return "dejar", ""
        if entrada.get("editada") or actual != entrada["publicada"]:
            return "conservar", "cambió después de instalar"
        return ("restaurar" if tenia else "borrar"), ""

    def _restaurar_ruta(self, ruta: Path, entrada: dict) -> None:
        copia = self._copia(entrada)
        enlace = entrada.get("enlace")
        if entrada["clase"] == "modo":
            ruta.chmod(entrada["modo"])
        elif enlace is None:
            reponer(ruta, copia, None)
        else:
            if not ruta.is_symlink() or os.readlink(ruta) != enlace:
                reponer(ruta, None, enlace)
            if copia is not None and huella(ruta) != entrada.get("huella"):
                reponer(ruta.resolve(), copia, None)

    def _restaurar_entrada(
        self, clave: str, entrada: dict, *, simular: bool, purgar: bool
    ) -> bool:
        """Deshace una ruta; devuelve si hay que conservar su original."""
        ruta = Path(clave)
        for resto in sorted(temporales(ruta)):
            if str(resto) not in entrada["temporales"]:
                informar(f"  {'borrar':<10} {resto} (a medio escribir)")
                if not simular:
                    borrar(resto)
        decision, motivo = self.decidir(clave, entrada, purgar=purgar)
        if decision != "dejar" and entrada["clase"] in NUESTRAS:
            self._apartar_ediciones(ruta, entrada, simular=simular)
        # Del archivo de atajos ya informa atajos.py.
        if decision != "dejar" and entrada["clase"] != "atajos":
            informar(f"  {decision:<10} {clave}" + (f" ({motivo})" if motivo else ""))
        if not simular and decision == "restaurar":
            self._restaurar_ruta(ruta, entrada)
        elif not simular and decision == "borrar":
            borrar(ruta)
        return decision == "conservar"

    def restaurar(
        self, clases: tuple[str, ...], *, simular: bool, purgar: bool = False
    ) -> list[str]:
        """Deshace las rutas de esas clases y devuelve las que se conservan.

        Una ruta que falla no impide deshacer las demás: se cuenta en ``fallos``.

        El manifiesto no cambia aquí: si algo falla o se corta, se repite
        entero, y lo que ya está como al principio se deja estar.
        """
        self.cerrar_tanda()
        conservadas = []
        # Los ajustes van al final: su carpeta contiene también cosas nuestras.
        for clave, entrada in sorted(
            self.datos["entradas"].items(),
            key=lambda par: par[1]["clase"] == "datos",
        ):
            if entrada["clase"] not in clases:
                continue
            try:
                if self._restaurar_entrada(
                    clave, entrada, simular=simular, purgar=purgar
                ):
                    conservadas.append(clave)
            except OSError as error:
                self.fallos += 1
                informar(f"ERROR: {clave}: {error}")
        return conservadas

    def cerrar(self) -> None:
        """Da la restauración por terminada.

        El cambio de nombre es el punto sin retorno, y es atómico: antes, el
        respaldo está entero; después, ya no hace falta.
        """
        if "paneles" in self.datos:
            raise OSError("quedan paneles de Plasma por devolver")
        quedan = [
            entrada["copia"]
            for clave, entrada in self.datos["entradas"].items()
            if "copia" in entrada
            and self.decidir(clave, entrada, purgar=False)[0] == "conservar"
        ]
        self.datos["rematar"] = {"quedan": quedan}
        self.guardar_manifiesto()
        base = f"{self.carpeta.name}-{time.strftime('%Y%m%d-%H%M%S')}"
        destino = self.carpeta.with_name(base)
        veces = 1
        while destino.exists():
            veces += 1
            destino = self.carpeta.with_name(f"{base}-{veces}")
        self.carpeta.rename(destino)
        sincronizar_nodo(destino.parent)
        rematar(destino)


def rematar(carpeta: Path) -> None:
    """Limpia un respaldo ya restaurado. Se puede repetir si se corta."""
    respaldo = Respaldo(carpeta)
    orden = respaldo.datos.get("rematar")
    if orden is None:
        return
    # Repara los dos: el segundo se borra antes que el principal.
    respaldo.guardar_manifiesto()
    quedan = {carpeta / copia for copia in orden["quedan"]}
    if (carpeta / "archivos").is_dir():
        for copia in (carpeta / "archivos").iterdir():
            if copia not in quedan:
                borrar(copia)
    # Ya no describe lo que queda: ejecutarlo desharía cosas del usuario.
    borrar(carpeta / "recuperar.sh")
    paneles = sorted((carpeta / "paneles").glob("devueltos-*.json"))
    guarda = bool(quedan) or bool(paneles) or (carpeta / "editados").is_dir()
    if paneles:
        # Es la única copia: que la borre quien los vea bien.
        programa = shlex.quote(str(carpeta / "paneles" / "paneles.py"))
        dudosas = [copia for copia in paneles if copia.stem.endswith(DUDOSO)]
        if dudosas:
            informar("Hay otros paneles de Plasma en el sitio de los guardados.")
            informar("Para añadir los guardados junto a ellos:")
            for copia in dudosas:
                informar(f"  python3 -B {programa} devolver --copia {copia.name} --forzar")
        if paneles[-1] not in dudosas:
            informar("Tus paneles de Plasma han vuelto. Por si falta algo, hay copia:")
            informar(f"  python3 -B {programa} devolver --copia {paneles[-1].name}")
        informar(f"Cuando los veas bien puedes borrar {carpeta / 'paneles'}")
    if quedan or (carpeta / "editados").is_dir():
        informar(f"Quedan copias que no se restauraron solas en {carpeta}:")
        for clave, entrada in respaldo.datos["entradas"].items():
            if entrada.get("copia") in orden["quedan"]:
                informar(f"  {entrada['copia']}  original de {clave}")
            for editado in sorted((carpeta / "editados").glob("*")):
                if re.fullmatch(re.escape(entrada["nombre"]) + r"(-\d+)?", editado.name):
                    informar(f"  editados/{editado.name}  tu versión de {clave}")
    if not guarda:
        for hijo in carpeta.iterdir():
            if hijo != carpeta / "manifest.json":
                borrar(hijo)

    def quitar_vacias(carpetas: list[str]) -> None:
        for creada in sorted(carpetas, key=len, reverse=True):
            # Si dentro queda algo, no es nuestro: la carpeta se conserva.
            with contextlib.suppress(OSError):
                Path(creada).rmdir()

    creadas = respaldo.datos["carpetas"]
    if not guarda and carpeta.name != TRANSITO:
        # Fuera de las carpetas que hay que quitar, que si no no estarían vacías.
        base = next(padre for padre in carpeta.parents if str(padre) not in creadas)
        borrar(base / TRANSITO)
        with contextlib.suppress(OSError):
            carpeta = carpeta.rename(base / TRANSITO)
    quitar_vacias(creadas)
    if guarda:
        del respaldo.datos["rematar"]
        respaldo.guardar_manifiesto()
        return
    # Lo último: mientras exista el manifiesto se puede volver a rematar.
    (carpeta / "manifest.json").unlink()
    carpeta.rmdir()


def terminar_pendientes(carpeta: Path) -> None:
    """Acaba lo que dejara a medias un corte anterior."""
    transito = [padre / TRANSITO for padre in carpeta.parents]
    for otra in [carpeta, *carpeta.parent.glob(f"{carpeta.name}-*"), *transito]:
        if not otra.is_dir():
            continue
        try:
            datos = Respaldo(otra).datos
            # Antes del cambio de nombre no se ha borrado nada: el respaldo
            # sigue en vigor, y desinstalar repite entera la restauración.
            pendiente = "rematar" in datos and not (otra == carpeta and datos["entradas"])
        except ManifiestoDanadoError:
            if otra == carpeta:
                raise
            print(f"AVISO: se omite un respaldo antiguo dañado: {otra}", file=sys.stderr)
            continue
        if pendiente:
            rematar(otra)
        elif otra in transito:
            # Sin manifiesto: recién creada o ya vaciada.
            borrar(otra)


def leer_objetivos() -> list[tuple[str, Path]]:
    """Lee ``clase<TAB>ruta`` de la entrada estándar."""
    objetivos = []
    for linea in sys.stdin.read().split("\n"):
        clase, _, ruta = linea.partition("\t")
        if clase in CLASES and ruta:
            objetivos.append((clase, Path(ruta)))
    return objetivos


def mostrar_plan(respaldo: Respaldo, objetivos: list[tuple[str, Path]]) -> None:
    """Lista qué le pasaría a cada ruta, sin escribir nada."""
    for clase, ruta in objetivos:
        if clase == "datos":
            print(f"  ajustes    {ruta} (los escribe la shell al usarla)")
        elif clase == "modo":
            print(f"  permisos   {ruta}")
        elif clase in ("copia", "atajos"):
            if existe(ruta):
                print(f"  modificar  {ruta} (puede cambiar; se guarda copia)")
        elif not existe(ruta):
            print(f"  crear      {ruta}")
        elif str(ruta) in respaldo.datos["entradas"]:
            print(f"  actualizar {ruta}")
        else:
            print(f"  reemplazar {ruta} (se guarda copia)")


def orden_restaurar(opciones: argparse.Namespace) -> int:
    """``restaurar``: todo, o sólo las aplicaciones con ``--solo-apps``."""
    lectura = Respaldo(opciones.carpeta)
    if not lectura.existe():
        return 0
    clases = ("salida", "fusion") if opciones.solo_apps else CLASES
    if opciones.simular:
        lectura.restaurar(clases, simular=True, purgar=opciones.purgar)
        return 0
    with Respaldo.abierto(opciones.carpeta) as respaldo:
        conservadas = respaldo.restaurar(clases, simular=False, purgar=opciones.purgar)
        if respaldo.fallos:
            return 1
        if opciones.solo_apps:
            for clave, entrada in list(respaldo.datos["entradas"].items()):
                if entrada["clase"] in clases and clave not in conservadas:
                    del respaldo.datos["entradas"][clave]
    return 0


def explicar_danado(carpeta: Path) -> None:
    """Qué hacer a mano cuando no sirve ninguno de los dos manifiestos."""
    aparte = shlex.quote(str(carpeta.with_name("respaldo-danado")))
    indice = shlex.quote(str(carpeta / "recuperar.sh"))
    print(
        f"ERROR: los dos manifiestos del respaldo están dañados o faltan: {carpeta}\n"
        "       No se ha cambiado nada. Para volver a como estaba todo, a mano:\n"
        "       1. Lee el índice recuperar.sh: dice de qué ruta es cada copia. No\n"
        "          borra nada; lo que haya ahora se mueve a la carpeta apartado.\n"
        "          Quita las líneas que no quieras y ejecútalo:\n"
        f"          $ sh {indice}\n"
        "       2. Si ha terminado sin errores, aparta el respaldo, sin borrarlo:\n"
        f"          $ mv {shlex.quote(str(carpeta))} {aparte}\n"
        "       3. Cierra la sesión y vuelve a entrar. Si Meta no abre el lanzador,\n"
        "          asígnala en Preferencias del sistema > Atajos.\n"
        "       No hace falta ejecutar después ./install.sh desinstalar.",
        file=sys.stderr,
    )


def comprobar(respaldo: Respaldo) -> None:
    """Avisa si se está usando sólo uno de los dos manifiestos."""
    principal, _ = respaldo.manifiestos
    if respaldo.danados:
        print(
            f"AVISO: está dañado {respaldo.danados[0]}; se usa el otro manifiesto.",
            file=sys.stderr,
        )
    elif respaldo.existe() and not principal.is_file():
        print(f"AVISO: falta {principal}; se usa su copia.", file=sys.stderr)


def main() -> int:
    """Órdenes que usa install.sh."""
    # Un nombre de archivo puede no ser UTF-8 válido.
    for flujo in (sys.stdin, sys.stdout, sys.stderr):
        flujo.reconfigure(errors="surrogateescape")
    analizador = argparse.ArgumentParser(description="Respaldo de Caparazón")
    analizador.add_argument("--carpeta", type=Path, required=True)
    ordenes = analizador.add_subparsers(dest="orden", required=True)
    ordenes.add_parser("tabla").add_argument("archivo", type=Path)
    ordenes.add_parser("tiene").add_argument("ruta")
    for orden in (
        "guardar", "despejar", "sellar", "abrir-tanda", "cerrar-tanda",
        "cerrar", "pendientes", "plan", "restos", "servicios", "estado",
        "comprobar", "bloquear",
    ):
        ordenes.add_parser(orden)
    servicio = ordenes.add_parser("servicio")
    for argumento in ("nombre", "habilitado", "activo"):
        servicio.add_argument(argumento)
    restaurar = ordenes.add_parser("restaurar")
    for argumento in ("--simular", "--solo-apps", "--purgar"):
        restaurar.add_argument(argumento, action="store_true")
    opciones = analizador.parse_args()

    lee = opciones.orden in (
        "tabla", "tiene", "plan", "restos", "servicios", "estado", "comprobar",
    )  # fmt: skip
    if not lee and not getattr(opciones, "simular", False):
        try:
            tomar_cerrojo(avisar=opciones.orden == "bloquear")
        except OcupadoError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return OCUPADO
    if opciones.orden == "bloquear":
        return 0
    # Órdenes de sólo lectura: no crean ni la carpeta del respaldo.
    try:
        lectura = Respaldo(opciones.carpeta)
    except ManifiestoDanadoError:
        explicar_danado(opciones.carpeta)
        return 1
    match opciones.orden:
        case "restaurar":
            return orden_restaurar(opciones)
        case "pendientes":
            terminar_pendientes(opciones.carpeta)
            return 0
        case "tabla":
            for clase, ruta in leer_tabla(opciones.archivo, dict(os.environ)):
                print(f"{clase}\t{ruta}")
            return 0
        case "plan":
            mostrar_plan(lectura, leer_objetivos())
            return 0
        case "restos":
            for clase, ruta in leer_objetivos():
                if clase in NUESTRAS and existe(ruta):
                    print(f"  {ruta}")
            return 0
        case "tiene":
            return 0 if opciones.ruta in lectura.datos["entradas"] else 1
        case "estado":
            print(lectura.datos["estado"] if lectura.existe() else "ninguno")
            return 0
        case "comprobar":
            comprobar(lectura)
            return 0
        case "servicios":
            for nombre, estado in lectura.datos["servicios"].items():
                print(nombre, estado["habilitado"] or "-", estado["activo"] or "-")
            return 0

    if opciones.orden == "guardar":
        terminar_pendientes(opciones.carpeta)
    elif not lectura.existe():
        return 0
    try:
        with Respaldo.abierto(opciones.carpeta) as respaldo:
            match opciones.orden:
                case "guardar":
                    respaldo.guardar(leer_objetivos())
                case "despejar":
                    respaldo.despejar()
                case "sellar":
                    respaldo.sellar()
                case "abrir-tanda":
                    respaldo.abrir_tanda()
                case "cerrar-tanda":
                    respaldo.cerrar_tanda()
                case "cerrar":
                    respaldo.cerrar()
                case "servicio":
                    respaldo.datos["servicios"].setdefault(
                        opciones.nombre,
                        {"habilitado": opciones.habilitado, "activo": opciones.activo},
                    )
    except (OSError, shutil.Error) as error:
        print(f"ERROR: no se pudo completar el respaldo: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
