"""Aislamiento común: ningún test toca la sesión del usuario.

El instalador, el actualizador y ``paneles.py`` buscan procesos en ``/proc`` y
les mandan señales: lanzados desde la sesión pueden cerrar el plasmashell de
verdad. Los tests que los ejecutan llevan la marca ``needs_sandbox`` y sólo
corren en el espacio de PID propio que crea ``scripts/run-tests``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Inodo fijo del espacio de PID inicial (PROC_PID_INIT_INO en el núcleo).
HOST_PID_NAMESPACE = 0xEFFFFFFC
SKIP_REASON = (
    "manda señales a procesos y podría cerrar tu plasmashell: "
    "usa scripts/run-tests, que lo ejecuta aislado"
)
SIGNALLING_SCRIPTS = {
    "install.sh",
    "paneles.py",
    "procesos.py",
    "recuperar.sh",
    "caparazon-update.sh",
    "caparazon-guardian.sh",
    "caparazon-repair",
}


def _sandboxed() -> bool:
    """Si los procesos de la sesión no se ven desde aquí. En la duda, no."""
    try:
        return (
            Path("/proc/self/ns/pid").stat().st_ino != HOST_PID_NAMESPACE
            # /proc tiene que ser el de este espacio, no el de fuera.
            and Path("/proc/self").readlink().name == str(os.getpid())
            and Path("/proc/1/comm").read_text(encoding="utf-8") == "bwrap\n"
        )
    except OSError:
        return False


SANDBOXED = _sandboxed()


def _block_signalling_scripts(event: str, args: tuple[object, ...]) -> None:
    """Red de seguridad: para el test al que se le olvidó la marca."""
    if event != "subprocess.Popen":
        return
    command = args[1]
    words = command if isinstance(command, (list, tuple)) else str(command).split()
    names = {os.path.basename(os.fsdecode(word)) for word in words}
    if blocked := names & SIGNALLING_SCRIPTS:
        pytest.fail(
            f"{', '.join(sorted(blocked))} sin aislar: "
            "falta la marca needs_sandbox en este test"
        )


def pytest_configure(config: pytest.Config) -> None:
    if SANDBOXED:
        return
    if "CAPARAZON_TEST_SANDBOX" in os.environ:
        # Omitirlos aquí en silencio haría pasar por completa una suite a medias.
        raise pytest.UsageError("scripts/run-tests no ha aislado los procesos")
    sys.addaudithook(_block_signalling_scripts)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if SANDBOXED:
        return
    for item in items:
        if item.get_closest_marker("needs_sandbox"):
            item.add_marker(pytest.mark.skip(reason=SKIP_REASON))


@pytest.fixture(autouse=True)
def _no_session_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    """Apunta el bus de sesión a un socket inexistente.

    Varios tests anteponen binarios falsos al PATH real. Si a uno le falta el
    qdbus falso, el CLI encontraría el del sistema y podría cerrar la sesión.
    """
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
