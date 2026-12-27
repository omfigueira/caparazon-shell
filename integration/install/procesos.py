#!/usr/bin/env python3
"""Para los procesos que lanzó Caparazón desde unos scripts concretos.

Compara los argumentos exactos de cada proceso del usuario, no un patrón: un
``pkill -f`` se llevaría por delante el editor que tenga abierto el script o
una copia ejecutada desde otro sitio.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import sys
import time
from pathlib import Path

from respaldo import informar

INTERPRETE = re.compile(r"^(ba|da)?sh$|^python3?(\.\d+)?$")
ESPERA_SEGUNDOS = 3.0


def argumentos(pid: int) -> list[str]:
    """Argumentos de un proceso; vacío si ya no está o no es legible."""
    try:
        return os.fsdecode(Path(f"/proc/{pid}/cmdline").read_bytes()).split("\0")[:-1]
    except OSError:
        return []


def padre(pid: int) -> int:
    """PID del padre, o 0 si no se puede leer."""
    try:
        estado = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        return int(estado.rpartition(")")[2].split()[1])
    except (OSError, IndexError, ValueError):
        return 0


def ejecuta(argv: list[str], script: str) -> bool:
    """Si esos argumentos son la ejecución de ese script y no otra cosa."""
    if argv[:1] == [script]:
        return True
    return (
        len(argv) > 1
        and argv[1] == script
        and INTERPRETE.match(os.path.basename(argv[0])) is not None
    )


def buscar(scripts: list[str]) -> dict[int, list[str]]:
    """Procesos del usuario que ejecutan alguno de esos scripts."""
    propios: dict[int, list[str]] = {}
    for entrada in Path("/proc").iterdir():
        if not entrada.name.isdigit() or int(entrada.name) == os.getpid():
            continue
        with contextlib.suppress(OSError):
            if entrada.stat().st_uid == os.getuid():
                propios[int(entrada.name)] = argumentos(int(entrada.name))
    elegidos = {
        pid: argv
        for pid, argv in propios.items()
        if any(ejecuta(argv, script) for script in scripts)
    }
    # El guardián sigue el log con un `tail -F` que le sobreviviría. Sus otros
    # hijos no se tocan: puede haber lanzado él la shell.
    for pid, argv in propios.items():
        if (
            argv[:2] == ["tail", "-F"]
            and "/quickshell/by-pid/" in argv[-1]
            and padre(pid) in elegidos
        ):
            elegidos[pid] = argv
    return elegidos


def main() -> int:
    """``procesos.py [--simular] <script>...``"""
    scripts = [valor for valor in sys.argv[1:] if valor != "--simular"]
    elegidos = buscar(scripts)
    for pid, argv in elegidos.items():
        informar(f"  parar      {' '.join(argv)} (PID {pid})")
    if "--simular" in sys.argv[1:]:
        return 0
    for pid in elegidos:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
    limite = time.monotonic() + ESPERA_SEGUNDOS
    # Se compara también el argv: un PID reutilizado ya no es el nuestro.
    while vivos := [pid for pid, argv in elegidos.items() if argumentos(pid) == argv]:
        if time.monotonic() > limite:
            for pid in vivos:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            break
        time.sleep(0.05)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
