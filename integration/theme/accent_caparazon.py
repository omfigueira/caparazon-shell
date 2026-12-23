#!/usr/bin/env python3
"""Capa sobre el motor accent-theme que decide hasta dónde llega el tema.

El motor tematiza por su cuenta muchas aplicaciones (GTK, Konsole, Kate,
Brave, Equibop, OBS...). Con ``--alcance caparazon``, el valor por defecto, esta
capa anula esas escrituras y sólo deja registrar y generar las paletas de la
shell. Con ``--alcance apps`` deja trabajar al motor, pero respalda antes cada
archivo que va a tocar.

Si el motor cambia y ya no tiene las piezas que aquí se anulan, la capa se
niega a ejecutarlo (salida 78): sin eso, un cambio de nombre bastaría para que
volviera a escribir donde no debe.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

SALIDA_INCOMPATIBLE = 78
PREFIJO = "caparazon-shell"
# Funciones que generate_once llama para escribir fuera de la paleta.
ANULADAS = {
    "apply_app_integrations": lambda *_args, **_kwargs: (),
    "apply_live_integrations": lambda *_args, **_kwargs: (),
    "_sync_kde": lambda *_args, **_kwargs: None,
    "_sync_niri": lambda *_args, **_kwargs: None,
}
# Lo único que puede escribir además: su propio estado en ~/.cache/accent-theme.
PERMITIDAS = {"write_state"}
VERBOS = (
    "apply", "sync", "write", "restore", "inject", "deploy", "reload", "touch",
    "notify", "install", "update", "patch", "set",
)


class MotorIncompatibleError(RuntimeError):
    """El motor no tiene la forma que esta capa sabe acotar."""


def exigir(modulo: object, funcion: str, *nombres: str) -> None:
    """Comprueba que ``funcion`` existe y usa esos nombres globales.

    Que el nombre exista no basta: si la función dejara de usarlo, cambiarlo
    en el módulo no tendría efecto.
    """
    usados = getattr(getattr(modulo, funcion, None), "__code__", None)
    if usados is None:
        raise MotorIncompatibleError(f"falta {funcion}")
    for nombre in nombres:
        if nombre not in usados.co_names or not hasattr(modulo, nombre):
            raise MotorIncompatibleError(f"{funcion} ya no usa {nombre}")


def cargar(motor: Path):
    """Importa el motor desde su carpeta y comprueba que se puede acotar."""
    sys.path.insert(0, str(motor / "src"))
    try:
        from accent_theme import cli, generation, registry
        from accent_theme.paths import ThemePaths
    except Exception as error:
        raise MotorIncompatibleError(f"no se pudo importar: {error}") from error
    exigir(generation, "generate_once", "rebuild_config", *ANULADAS)
    exigir(registry, "rebuild_config", "load_registrations")
    exigir(registry, "load_registrations", "parse_descriptor", "_is_within")
    exigir(cli, "_handle_generate", "generate_once")
    exigir(cli, "_handle_watch", "DEFAULT_GENERATE_COMMAND")
    if (
        cli.generate_once is not generation.generate_once
        or generation.rebuild_config is not registry.rebuild_config
        or not callable(getattr(cli, "main", None))
    ):
        raise MotorIncompatibleError("sus módulos ya no comparten las funciones")
    for nombre in generation.generate_once.__code__.co_names:
        conocida = nombre in ANULADAS or nombre in PERMITIDAS
        if nombre.lstrip("_").split("_")[0] in VERBOS and not conocida:
            raise MotorIncompatibleError(f"generate_once llama a {nombre}, desconocida")
    return cli, generation, registry, ThemePaths


def acotar(generation, registry) -> None:
    """Deja el motor en lo justo: las paletas de Caparazón."""
    for nombre, nada in ANULADAS.items():
        setattr(generation, nombre, nada)
    cargar_todas = registry.load_registrations

    def solo_caparazon(paths):
        """Ignora, sin borrarlos, los registros de otras apps."""
        salidas = paths.home.resolve() / ".cache" / "caparazon"
        return tuple(
            registro
            for registro in cargar_todas(paths)
            if registro.name.startswith(PREFIJO)
            and registro.output_path.parent in (salidas, salidas.resolve())
        )

    registry.load_registrations = solo_caparazon


def registrar_sin_resolver(cli) -> None:
    """Hace que ``register`` apunte la ruta tal cual y no el destino del enlace.

    El motor la guardaría resuelta, y escribiría siempre en ese destino aunque
    el enlace ya no estuviera.
    """
    if not hasattr(cli, "expand_home_path"):
        raise MotorIncompatibleError("cli ya no usa expand_home_path")
    cli.expand_home_path = lambda ruta, casa: Path(
        os.path.abspath(casa / ruta.removeprefix("~/"))
    )


def omitir_externas(registry) -> dict[Path, Path]:
    """Hace que el motor omita los archivos enlazados fuera de HOME.

    Con uno solo se niega a generar todos. Devuelve los omitidos, ruta y
    destino real, que se rellena cada vez que se leen los registros.
    """
    omitidas: dict[Path, Path] = {}
    cargar_todas, dentro = registry.load_registrations, registry._is_within

    def cargar_internas(paths):
        """Los registros que acaban dentro de HOME."""
        omitidas.clear()
        for descriptor in paths.templates_d_dir.glob("*.toml"):
            salida = registry.parse_descriptor(descriptor).output_path
            ruta = paths.home / salida.removeprefix("~/")
            destino = ruta.resolve()
            # Sólo si es por un enlace: una ruta externa a las claras es un error.
            if ruta.is_relative_to(paths.home) and not dentro(destino, paths.home):
                omitidas[ruta] = destino
        externas = set(omitidas.values())
        registry._is_within = lambda ruta, casa: ruta in externas or dentro(ruta, casa)
        try:
            registros = cargar_todas(paths)
        finally:
            registry._is_within = dentro
        return tuple(uno for uno in registros if uno.output_path not in externas)

    registry.load_registrations = cargar_internas
    return omitidas


def marcar_temporales(registry) -> None:
    """Pone la marca de Caparazón a los temporales del motor.

    Si algo se corta, respaldo.py borra sólo los que la llevan: con el nombre
    que usa el motor podrían ser archivos de otro.
    """
    crear = tempfile.mkstemp

    def crear_marcado(suffix=None, prefix=None, **opciones):
        """Los que el motor crea junto a su destino empiezan por un punto."""
        if isinstance(prefix, str) and prefix.startswith("."):
            prefix += "caparazon-motor-"
        return crear(suffix=suffix, prefix=prefix, **opciones)

    tempfile.mkstemp = crear_marcado
    registro = getattr(registry, "TemplateRegistration", None)
    if hasattr(registro, "staging_path"):
        registro.staging_path = property(
            lambda propio: propio.output_path.with_name(
                f".{propio.output_path.stem}.caparazon-staging{propio.output_path.suffix}"
            )
        )


def generar_con_respaldo(
    ejecutar, carpeta: Path, tabla: Path, registry, paths, omitidas: dict[Path, Path]
) -> int:
    """Respalda lo que se va a tocar, genera y apunta qué quedó escrito."""
    # La capa vive junto a respaldo.py una vez instalada.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from respaldo import Respaldo, leer_tabla

    objetivos = leer_tabla(tabla, dict(os.environ))
    objetivos += [
        ("salida", registro.output_path)
        for registro in registry.load_registrations(paths)
        if not registro.name.startswith(PREFIJO)
    ]
    if not Respaldo(carpeta).existe():
        print(f"accent-theme: falta el respaldo {carpeta}", file=sys.stderr)
        return SALIDA_INCOMPATIBLE
    for ruta, destino in omitidas.items():
        print(
            f"AVISO: no se tematiza {ruta}: enlaza a {destino}, fuera de tu carpeta "
            "personal",
            file=sys.stderr,
        )
    with Respaldo.abierto(carpeta) as respaldo:
        respaldo.guardar(objetivos)
        respaldo.apartar_enlaces(omitidas)
        respaldo.abrir_tanda()
    try:
        return ejecutar()
    finally:
        with Respaldo.abierto(carpeta) as respaldo:
            respaldo.cerrar_tanda()


def main() -> int:
    """``accent_caparazon.py --motor DIR [opciones] -- <orden del motor>``"""
    argumentos = sys.argv[1:]
    corte = argumentos.index("--") if "--" in argumentos else len(argumentos)
    orden = argumentos[corte + 1 :]
    analizador = argparse.ArgumentParser(description="Motor de tema de Caparazón")
    analizador.add_argument("--motor", type=Path, required=True)
    analizador.add_argument("--alcance", choices=("caparazon", "apps"), required=True)
    analizador.add_argument("--envoltorio", default="accent-theme")
    analizador.add_argument("--respaldo", type=Path)
    analizador.add_argument("--tabla", type=Path)
    analizador.add_argument("--comprobar", action="store_true")
    opciones = analizador.parse_args(argumentos[:corte])

    try:
        cli, generation, registry, rutas = cargar(opciones.motor)
        registrar_sin_resolver(cli)
        if opciones.comprobar:
            return 0
        matugen = os.environ.get("MATUGEN", "")
        if matugen and not os.access(matugen, os.X_OK):
            # El motor seguiría con el matugen del PATH, que puede ser otro.
            raise MotorIncompatibleError(f"no se puede ejecutar MATUGEN={matugen}")
    except MotorIncompatibleError as error:
        print(f"accent-theme: Caparazón no usa este motor: {error}", file=sys.stderr)
        return SALIDA_INCOMPATIBLE

    # El vigilante regenera con una orden aparte: que pase también por aquí,
    # y no por el primer accent-theme que haya en el PATH.
    cli.DEFAULT_GENERATE_COMMAND = (opciones.envoltorio, "generate")

    marcar_temporales(registry)
    omitidas = omitir_externas(registry)

    if opciones.alcance == "caparazon":
        acotar(generation, registry)
        if orden[:1] == ["register"] and not any(
            valor.removeprefix("--app=").startswith(PREFIJO) for valor in orden[1:3]
        ):
            print(
                "accent-theme: sólo se registran plantillas de Caparazón "
                "(./install.sh --tema-apps para tematizar otras apps)",
                file=sys.stderr,
            )
            return 1
        return cli.main(orden)

    if orden[:1] == ["generate"] and opciones.respaldo and opciones.tabla:
        return generar_con_respaldo(
            lambda: cli.main(orden),
            opciones.respaldo,
            opciones.tabla,
            registry,
            rutas.from_environment(os.environ),
            omitidas,
        )
    return cli.main(orden)


if __name__ == "__main__":
    raise SystemExit(main())
