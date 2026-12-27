"""Contrato: los paneles de Plasma se quitan guardados y vuelven como estaban.

Plasma es de mentira, pero se porta como el de verdad en lo que importa: lee su
configuración al arrancar, la tiene en memoria y la reescribe al salir.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from test_install_rollback import (  # noqa: F401
    INSTALLER,
    MANIFESTS,
    REPOSITORY_ROOT,
    bounded,
    damage,
    environ,
    snapshot,
    write_executable,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.needs_sandbox

TOOL = REPOSITORY_ROOT / "integration/install/paneles.py"
APPLETS = "plasma-org.kde.plasma.desktop-appletsrc"

# Dos monitores, cada uno con su fondo y su panel. El 2 lleva la bandeja dentro
# (Plasma 6.7) y el 30 la antigua, en un contenedor aparte (el 40).
APPLETSRC = """[ActionPlugins][0]
RightButton;NoModifier=org.kde.contextmenu

[Containments][1]
activityId=0a1b
formfactor=0
lastScreen=0
location=0
plugin=org.kde.plasma.folder
wallpaperplugin=org.kde.image

[Containments][1][Applets][25]
plugin=org.kde.plasma.analogclock

[Containments][1][Applets][25][Configuration][General]
title=Reloj; del [escritorio]

[Containments][1][Wallpaper][org.kde.image][General]
Image=file:///fotos/mía.jpg

[Containments][2]
activityId=
formfactor=2
lastScreen=0
location=4
plugin=org.kde.panel
wallpaperplugin=org.kde.image

[Containments][2][Applets][3]
plugin=org.kde.plasma.kickoff

[Containments][2][Applets][3][Shortcuts]
global=Alt+F1

[Containments][2][Applets][5]
plugin=org.kde.plasma.icontasks

[Containments][2][Applets][5][Configuration][General]
launchers=applications:org.kde.dolphin.desktop,applications:firefox.desktop

[Containments][2][Applets][8]
plugin=org.kde.plasma.systemtray

[Containments][2][Applets][8][Applets][9]
plugin=org.kde.plasma.notifications

[Containments][2][Applets][8][General]
extraItems=org.kde.plasma.notifications

[Containments][2][General]
AppletOrder=3;5;8

[Containments][20]
activityId=0a1b
formfactor=0
lastScreen=1
location=0
plugin=org.kde.desktopcontainment

[Containments][30]
activityId=
formfactor=3
lastScreen=1
location=5
plugin=org.kde.panel

[Containments][30][Applets][31]
plugin=org.kde.plasma.systemtray

[Containments][30][Applets][31][Configuration]
SystrayContainmentId=40

[Containments][30][General]
AppletOrder=31

[Containments][40]
activityId=
formfactor=3
lastScreen=1
location=5
plugin=org.kde.plasma.private.systemtray

[Containments][40][Applets][41]
plugin=org.kde.plasma.volume

[ScreenMapping]
itemsOnDisabledScreens=
"""
PLASMASHELLRC = """[PlasmaViews][Panel 2]
floating=0
panelLengthMode=1
shell=org.kde.plasma.desktop

[PlasmaViews][Panel 2][Defaults]
thickness=52

[PlasmaViews][Panel 30]
panelVisibility=1
shell=org.kde.plasma.desktop

[Shell]
ShellPackage=org.kde.plasma.desktop
"""

# Se rompe al arrancar si existe `$FAKE_PLASMA/roto` y no tiene paneles, o
# siempre si pone "siempre".
FAKE_PLASMASHELL = r"""#!/usr/bin/env python3
import os, re, signal, sys, time
open("/proc/self/comm", "w").write("plasmashell")
base = os.environ["FAKE_PLASMA"]
config = os.path.join(os.environ["HOME"], ".config")
paths = [os.path.join(config, name) for name in
         ("plasma-org.kde.plasma.desktop-appletsrc", "plasmashellrc")]

def load(path):
    try:
        text = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        return {}
    groups, name = {}, ""
    for line in text.splitlines():
        if line.startswith("["):
            name = line
            groups.setdefault(name, [])
        elif line:
            groups.setdefault(name, []).append(line)
    return groups

applets, views = map(load, paths)
broken = os.path.join(base, "roto")
if os.path.exists(broken):
    always = open(broken).read() == "siempre"
    if always or not any("plugin=org.kde.panel" in body for body in applets.values()):
        sys.exit(1)
for name in list(views):
    panel = re.match(r"\[PlasmaViews\]\[Panel (\d+)\]", name)
    if panel and f"[Containments][{panel[1]}]" not in applets:
        del views[name]

def save(*_):
    for path, groups in zip(paths, (applets, views)):
        with open(path + ".x", "w", encoding="utf-8") as out:
            for name in sorted(groups):
                out.write(name + "\n" + "".join(l + "\n" for l in groups[name]) + "\n")
        if os.path.exists(path):
            os.chmod(path + ".x", os.stat(path).st_mode)
        os.replace(path + ".x", path)
    os._exit(0)

signal.signal(signal.SIGTERM, save)
open(os.path.join(base, "listo"), "w").close()
while True:
    time.sleep(0.02)
    pending = os.path.join(base, "ultimo-cambio")
    if os.path.exists(pending):
        # Cambio que sólo está en memoria hasta que sale.
        applets.setdefault("[Containments][2][General]", []).append("reciente=si")
        os.unlink(pending)
"""

FAKE_SYSTEMCTL = r"""#!/usr/bin/env python3
import os, signal, subprocess, sys, time
base, args = os.environ["FAKE_PLASMA"], [a for a in sys.argv[1:] if a != "--user"]
with open(os.path.join(base, "systemctl.log"), "a") as log:
    log.write(" ".join(args) + "\n")
pidfile = os.path.join(base, "pid")
unit = args[-1]

def pid():
    try:
        number = int(open(pidfile).read())
        return 0 if ") Z " in open(f"/proc/{number}/stat").read() else number
    except (OSError, ValueError):
        return 0

def state():
    if unit == "plasma-plasmashell.service":
        return "active" if pid() else "inactive"
    if unit == "caparazon-shell.service":
        down = os.path.exists(os.path.join(base, "caparazon-no-arranca"))
        return "failed" if down else "active"
    return "active"

if args[0] == "is-active":
    print(state())
elif args[0] == "show":
    sub = {"active": "running", "inactive": "dead"}.get(state(), state())
    main = pid() if unit.startswith("plasma") else 7
    print(f"ActiveState={state()}\nSubState={sub}\nMainPID={main}\nNRestarts=0")
elif args[0] == "stop" and unit == "plasma-plasmashell.service" and pid():
    number = pid()
    os.kill(number, signal.SIGTERM)
    while pid():
        time.sleep(0.01)
elif args[0] == "start" and unit == "plasma-plasmashell.service" and not pid():
    ready = os.path.join(base, "listo")
    if os.path.exists(ready):
        os.unlink(ready)
    child = subprocess.Popen([os.path.join(base, "plasmashell")],
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    open(pidfile, "w").write(str(child.pid))
    while child.poll() is None and not os.path.exists(ready):
        time.sleep(0.01)
    sys.exit(0 if child.poll() is None else 1)
"""

# Corta el programa en seco antes de la operación número CUT.
CUTTER = """
import os, runpy, signal, sys
left = int(os.environ["CUT"])
def hook(event, args):
    global left
    if event in ("os.rename", "subprocess.Popen", "shutil.rmtree"):
        left -= 1
        if left < 0:
            os.kill(os.getpid(), signal.SIGKILL)
sys.addaudithook(hook)
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""

# Ejecuta la orden INTRUDER justo antes de la escritura número AT.
INTRUDER = CUTTER.replace("CUT", "AT").replace(
    'event in ("os.rename", "subprocess.Popen", "shutil.rmtree")', 'event == "os.rename"'
).replace(
    "if left < 0:\n            os.kill(os.getpid(), signal.SIGKILL)",
    'if left == -1:\n            os.system(os.environ["INTRUDER"])',
)
MARK = f"{APPLETS}:[Caparazon]"


class Plasma:
    """La sesión de mentira y sus archivos."""

    def __init__(self, base: Path, environment: dict[str, str]) -> None:
        self.base = base
        self.environ = environment
        self.home = Path(environment["HOME"])
        self.applets = self.home / ".config" / APPLETS
        self.views = self.home / ".config/plasmashellrc"
        self.backup = self.home / ".local/share/caparazon/backup"

    def systemctl(self, *arguments: str) -> str:
        return subprocess.run(  # noqa: S603
            [str(self.base.parent / "bin/systemctl"), "--user", *arguments],
            env=self.environ,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()

    def running(self) -> bool:
        return self.systemctl("is-active", "plasma-plasmashell.service") == "active"

    def groups(self) -> dict[str, list[str]]:
        """Contenido de los dos archivos, sin contar el orden de los grupos."""
        found: dict[str, list[str]] = {}
        for path in (self.applets, self.views):
            name = ""
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("["):
                    name = f"{path.name}:{line}"
                    found[name] = []
                elif line:
                    found[name].append(line)
        return found

    def edit(self, old: str, new: str) -> None:
        """Un cambio del usuario: como lo haría plasmashell, y a disco."""
        self.systemctl("stop", "plasma-plasmashell.service")
        text = self.applets.read_text(encoding="utf-8")
        assert old in text
        self.applets.write_text(text.replace(old, new, 1), encoding="utf-8")
        self.systemctl("start", "plasma-plasmashell.service")

    def attempt(self, *command: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(  # noqa: S603
            command,
            env=self.environ | extra,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def tool(self, *arguments: str) -> str:
        command = [sys.executable, "-B", str(TOOL), *arguments]
        return bounded(self.environ, *command, "--carpeta", str(self.backup))


@pytest.fixture
def plasma(
    tmp_path: Path,
    environ: dict[str, str],  # noqa: F811
) -> Iterator[Plasma]:
    base = tmp_path / "plasma"
    base.mkdir()
    write_executable(base / "plasmashell", FAKE_PLASMASHELL)
    write_executable(tmp_path / "bin/systemctl", FAKE_SYSTEMCTL)
    write_executable(
        tmp_path / "bin/systemd-run",
        f'#!/bin/sh\necho "$*" >> {base}/systemd-run.log\n',
    )
    session = Plasma(
        base,
        environ | {"FAKE_PLASMA": str(base), "CAPARAZON_SEGUNDOS_ESTABLE": "0.1"},
    )
    session.applets.write_text(APPLETSRC, encoding="utf-8")
    session.applets.chmod(0o600)
    session.views.write_text(PLASMASHELLRC, encoding="utf-8")
    session.systemctl("start", "plasma-plasmashell.service")
    assert session.running()
    yield session
    session.systemctl("stop", "plasma-plasmashell.service")


@pytest.fixture
def with_backup(plasma: Plasma, monkeypatch: pytest.MonkeyPatch) -> Plasma:
    """Con el respaldo creado, para probar paneles.py sin instalar."""
    monkeypatch.syspath_prepend(str(TOOL.parent))
    respaldo = importlib.import_module("respaldo")
    with respaldo.Respaldo.abierto(plasma.backup):
        pass
    return plasma


def panels(plasma: Plasma) -> list[str]:
    return sorted(
        name.partition(":")[2]
        for name, body in plasma.groups().items()
        if "plugin=org.kde.panel" in body
    )


# --- con el instalador -------------------------------------------------------


def test_panels_leave_by_default_and_uninstalling_returns_them(plasma: Plasma) -> None:
    before = plasma.groups()

    plan = bounded(plasma.environ, str(INSTALLER), "--simular")
    assert "quitar     panel abajo de la pantalla 0" in plan
    assert plasma.groups() == before
    bounded(plasma.environ, str(INSTALLER))
    assert panels(plasma) == []
    bounded(plasma.environ, str(INSTALLER), "desinstalar")

    assert plasma.running()
    assert plasma.groups() == before


def test_panels_are_never_touched_if_asked_to_keep_them(plasma: Plasma) -> None:
    before = plasma.groups()
    pid = (plasma.base / "pid").read_text()
    keep = ("--con-panel-plasma", "instalar")

    plan = bounded(plasma.environ, str(INSTALLER), "--simular", *keep)
    bounded(plasma.environ, str(INSTALLER), *keep)
    # Una actualización recuerda la elección.
    bounded(plasma.environ, str(INSTALLER))
    bounded(plasma.environ, str(INSTALLER), "desinstalar")

    assert "Paneles de Plasma" not in plan
    assert plasma.groups() == before
    assert (plasma.base / "pid").read_text() == pid


def test_panels_leave_and_come_back_around_user_changes(plasma: Plasma) -> None:
    before = plasma.groups()

    plan = bounded(plasma.environ, str(INSTALLER), "--simular", "--sin-panel-plasma")
    assert "quitar     panel abajo de la pantalla 0 (3 widgets)" in plan
    assert "quitar     panel a la izquierda de la pantalla 1 (1 widgets)" in plan
    assert plasma.groups() == before
    # Un ajuste recién hecho, que plasmashell aún no ha escrito.
    (plasma.base / "ultimo-cambio").touch()
    time.sleep(0.2)
    output = bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")

    assert plasma.running()
    assert panels(plasma) == []
    assert "paneles/paneles.py" in output
    left = plasma.groups()
    assert left.pop(MARK)
    before[f"{APPLETS}:[Containments][2][General]"].append("reciente=si")
    assert left.items() <= before.items()
    assert f"{APPLETS}:[Containments][1][Applets][25]" in left

    # El usuario cambia el fondo; una actualización recuerda la elección.
    plasma.edit("Image=file:///fotos/mía.jpg", "Image=file:///fotos/otra.jpg")
    bounded(plasma.environ, str(INSTALLER))
    assert panels(plasma) == []
    plan = bounded(plasma.environ, str(INSTALLER), "desinstalar", "--simular")
    assert plan.count("devolver   panel") == 2

    output = bounded(plasma.environ, str(INSTALLER), "desinstalar")

    assert plasma.running()
    wallpaper = f"{APPLETS}:[Containments][1][Wallpaper][org.kde.image][General]"
    before[wallpaper] = ["Image=file:///fotos/otra.jpg"]
    assert plasma.groups() == before
    assert output.index("devolver   panel") < output.index("deshabilitar caparazon")
    assert not plasma.backup.exists()
    assert "Quedan copias" not in output
    # Se queda una copia de los paneles, y se dice cómo usarla.
    [dated] = plasma.backup.parent.glob("backup-*")
    assert f"{dated}/paneles/paneles.py devolver --copia devueltos-" in output


def test_only_the_panels_come_back_without_uninstalling(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    installed = plasma.home / ".local/bin/caparazon-wm"
    content = installed.read_bytes()

    bounded(plasma.environ, str(INSTALLER), "--con-panel-plasma")

    assert plasma.groups() == before
    assert installed.read_bytes() == content
    # Queda recordado, y no cuenta como una edición del usuario.
    bounded(plasma.environ, str(INSTALLER))
    assert plasma.groups() == before
    assert "apartar" not in bounded(plasma.environ, str(INSTALLER), "desinstalar")


def test_keeping_the_panels_is_remembered_on_old_installs(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--con-panel-plasma", "instalar")
    conf = plasma.home / ".config/caparazon/install.conf"
    text = conf.read_text(encoding="utf-8")
    conf.write_text(text.replace("panel=con\n", ""), encoding="utf-8")

    bounded(plasma.environ, str(INSTALLER), "--con-panel-plasma")
    bounded(plasma.environ, str(INSTALLER))

    assert plasma.groups() == before


def test_panels_stay_if_caparazon_does_not_run(plasma: Plasma) -> None:
    before = plasma.groups()
    pid = (plasma.base / "pid").read_text()
    (plasma.base / "caparazon-no-arranca").touch()

    output = bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")

    assert "los paneles de Plasma se quedan" in output
    assert plasma.groups() == before
    assert (plasma.base / "pid").read_text() == pid


def test_uninstall_stops_before_leaving_no_bar(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    (plasma.base / "systemctl.log").unlink()
    broken = plasma.base / "roto"
    broken.write_text("siempre")

    result = subprocess.run(  # noqa: S603
        [str(INSTALLER), "desinstalar"],
        env=plasma.environ,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode != 0
    assert "no se desinstala nada" in result.stderr
    log = (plasma.base / "systemctl.log").read_text(encoding="utf-8")
    assert "caparazon-shell.service" not in log
    broken.unlink()
    bounded(plasma.environ, str(INSTALLER), "desinstalar")
    assert plasma.running()
    assert plasma.groups() == before


def test_the_manual_recovery_also_brings_the_panels_back(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    for manifest in MANIFESTS:
        damage(plasma.backup / manifest, "truncado")

    bounded(plasma.environ, "sh", str(plasma.backup / "recuperar.sh"))

    assert plasma.running()
    assert plasma.groups() == before


# --- paneles.py --------------------------------------------------------------


def test_used_ids_are_replaced_everywhere(with_backup: Plasma) -> None:
    plasma = with_backup
    before = plasma.groups()
    plasma.tool("quitar")
    # Con los paneles fuera, Plasma reutiliza sus números.
    plasma.edit(
        "[Containments][20]\n",
        "[Containments][1][Applets][8]\nplugin=org.kde.plasma.notes\n\n"
        "[Containments][30]\nformfactor=0\nlocation=0\nplugin=org.kde.x\n\n"
        "[Containments][40]\nformfactor=2\nlocation=3\nplugin=org.kde.panel\n\n"
        "[Containments][20]\n",
    )
    user = plasma.groups()
    assert user.pop(MARK)

    plasma.tool("devolver")

    after = plasma.groups()
    assert user.items() <= after.items()
    new = {name: body for name, body in after.items() if name not in user}
    # 8, 30 y 40 estaban cogidos; el mayor era el 41.
    expected = {}
    for name, body in before.items():
        if name in user and user[name] == body:
            continue
        renamed = (
            name.replace("[Applets][8]", "[Applets][42]")
            .replace("[Containments][30]", "[Containments][43]")
            .replace("[Containments][40]", "[Containments][44]")
            .replace("[Panel 30]", "[Panel 43]")
        )
        expected[renamed] = [
            {
                "AppletOrder=3;5;8": "AppletOrder=3;5;42",
                "SystrayContainmentId=40": "SystrayContainmentId=44",
            }.get(line, line)
            for line in body
        ]
    assert new == expected


@pytest.mark.parametrize("how", ["quitar", "devolver"])
def test_a_plasma_that_does_not_come_back_is_undone(
    with_backup: Plasma, how: str
) -> None:
    plasma = with_backup
    before = plasma.groups()
    broken = plasma.base / "roto"
    if how == "devolver":
        plasma.tool("quitar")
        broken.write_text("siempre")
    else:
        broken.write_text("sin paneles")
    now = plasma.groups()
    command = [sys.executable, "-B", str(TOOL), how, "--carpeta", str(plasma.backup)]

    result = subprocess.run(  # noqa: S603
        command,
        env=plasma.environ,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 1
    assert plasma.groups() == now
    if how == "quitar":
        assert plasma.running()
    else:
        assert "systemctl --user start plasma-plasmashell.service" in result.stderr
    broken.unlink()
    plasma.tool("devolver")
    if not plasma.running():
        plasma.systemctl("start", "plasma-plasmashell.service")
    assert plasma.groups() == before


@pytest.mark.parametrize("how", ["quitar", "devolver"])
def test_any_cut_is_recovered(with_backup: Plasma, how: str) -> None:
    """Un kill -9 antes de cada escritura y de cada orden a systemd."""
    plasma = with_backup
    before = plasma.groups()
    cutter = [sys.executable, "-B", "-c", CUTTER, str(TOOL), how]
    for cut in range(200):
        if how == "devolver":
            plasma.tool("quitar")
        result = subprocess.run(  # noqa: S603
            [*cutter, "--carpeta", str(plasma.backup)],
            env=plasma.environ | {"CUT": str(cut)},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if not plasma.running():
            # De esto se encarga el temporizador, puesto antes de pararlo.
            log = (plasma.base / "systemd-run.log").read_text(encoding="utf-8")
            assert "start plasma-plasmashell.service" in log
            if cut % 2:
                plasma.systemctl("start", "plasma-plasmashell.service")
        plasma.tool("devolver")
        assert plasma.running(), cut
        assert plasma.groups() == before, cut
        if result.returncode == 0:
            break
        assert result.returncode == -signal.SIGKILL, result.stderr
    else:
        pytest.fail("no termina nunca")
    assert cut > 8


def test_plasma_started_by_hand_is_saved_too(with_backup: Plasma) -> None:
    """``plasmashell --replace``: vive fuera de su unidad."""
    plasma = with_backup
    before = plasma.groups()
    (plasma.base / "pid").write_text("0")
    assert not plasma.running()

    plasma.tool("quitar")

    assert plasma.running()
    assert panels(plasma) == []
    plasma.tool("devolver")
    assert plasma.groups() == before


def test_without_plasma_running_it_is_not_started(with_backup: Plasma) -> None:
    plasma = with_backup
    before = plasma.groups()
    plasma.tool("quitar")
    plasma.systemctl("stop", "plasma-plasmashell.service")

    plasma.tool("devolver")

    assert not plasma.running()
    assert plasma.groups() == before
    assert plasma.applets.stat().st_mode & 0o777 == 0o600


def test_a_panel_added_later_is_kept(with_backup: Plasma) -> None:
    plasma = with_backup
    plasma.tool("quitar")
    mine = (
        "[Containments][50]\nformfactor=2\nlastScreen=0\nlocation=3\n"
        "plugin=org.kde.panel\n\n[ScreenMapping]\n"
    )
    plasma.edit("[ScreenMapping]\n", mine)

    plasma.tool("quitar")
    assert panels(plasma) == ["[Containments][50]"]
    plasma.tool("devolver")

    assert panels(plasma) == [f"[Containments][{n}]" for n in (2, 30, 50)]


def test_the_saved_state_is_kept_twice(with_backup: Plasma) -> None:
    plasma = with_backup
    plasma.tool("quitar")
    manifest = json.loads((plasma.backup / "manifest.json").read_text())
    copy = json.loads((plasma.backup / "paneles/guardado.json").read_text())
    assert copy["guardado"] == manifest["paneles"]["guardado"]
    plasma.tool("devolver")
    assert "paneles" not in json.loads((plasma.backup / "manifest.json").read_text())
    [kept] = (plasma.backup / "paneles").glob("*.json")
    assert json.loads(kept.read_text())["guardado"] == copy["guardado"]


# --- una sola ejecución a la vez ---------------------------------------------


@contextlib.contextmanager
def lock(home: Path) -> Iterator[None]:
    descriptor = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def test_a_second_run_leaves_at_once(plasma: Plasma) -> None:
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    # Nada de lo que queda en marcha (plasmashell) se ha llevado el cerrojo.
    assert plasma.running()
    updater = str(REPOSITORY_ROOT / "integration/bin/caparazon-update.sh")
    python = [sys.executable, "-B"]
    folder = ["--carpeta", str(plasma.backup)]
    with lock(plasma.home):
        before = snapshot(plasma.home)
        for command in (
            [str(INSTALLER), "-y"],
            [str(INSTALLER), "desinstalar"],
            [str(INSTALLER), "--con-panel-plasma"],
            [*python, str(TOOL), "devolver", *folder],
            [*python, str(TOOL.with_name("respaldo.py")), *folder, "cerrar"],
            ["sh", str(plasma.backup / "recuperar.sh")],
        ):
            # Ni siquiera con la variable de una ejecución anterior.
            for extra in ({}, {"CAPARAZON_CERROJO": "9"}):
                result = plasma.attempt(*command, **extra)
                assert result.returncode == 75, (command, result.stderr)
                assert "otra ejecución de Caparazón" in result.stderr
        assert snapshot(plasma.home) == before
        assert plasma.attempt(updater, str(REPOSITORY_ROOT)).returncode == 75
        # Mirar sí se puede.
        plan = plasma.attempt(str(INSTALLER), "desinstalar", "--simular")
        assert plan.returncode == 0, plan.stderr
    bounded(plasma.environ, str(INSTALLER), "desinstalar")


def test_a_killed_run_frees_the_lock(with_backup: Plasma) -> None:
    plasma = with_backup
    cutter = [sys.executable, "-B", "-c", CUTTER, str(TOOL), "quitar"]
    killed = plasma.attempt(*cutter, "--carpeta", str(plasma.backup), CUT="6")
    assert killed.returncode == -signal.SIGKILL
    with lock(plasma.home):
        pass


@pytest.mark.parametrize("how", ["quitar", "devolver"])
def test_overlapping_runs_never_lose_the_panels(with_backup: Plasma, how: str) -> None:
    plasma = with_backup
    before = plasma.groups()
    command = [sys.executable, "-B", str(TOOL), how, "--carpeta", str(plasma.backup)]
    for gap in (0, 0.05, 0.1, 0.2, 0.4):
        if how == "devolver":
            plasma.tool("quitar")
        runs = []
        for _ in range(2):
            runs.append(subprocess.Popen(command, env=plasma.environ))  # noqa: S603
            time.sleep(gap)
        codes = {run.wait(60) for run in runs}
        assert codes <= {0, 75}
        assert 0 in codes
        assert len(panels(plasma)) == (0 if how == "quitar" else 2)
        plasma.tool("devolver")
        assert plasma.groups() == before


# --- otros programas en medio ------------------------------------------------


@pytest.mark.parametrize("how", ["quitar", "devolver"])
def test_a_plasmashell_started_by_others_does_not_undo_it(
    with_backup: Plasma, how: str
) -> None:
    """El intruso lee lo viejo y lo reescribe al salir."""
    plasma = with_backup
    before = plasma.groups()
    start = "systemctl --user start plasma-plasmashell.service"
    intruder = [sys.executable, "-B", "-c", INTRUDER, str(TOOL), how]
    for at in range(30):
        if how == "devolver":
            plasma.tool("quitar")
        result = plasma.attempt(
            *intruder, "--carpeta", str(plasma.backup), AT=str(at), INTRUDER=start
        )
        assert result.returncode == 0, (at, result.stderr)
        # Que salga y reescriba lo que tenga en memoria.
        plasma.systemctl("stop", "plasma-plasmashell.service")
        plasma.systemctl("start", "plasma-plasmashell.service")
        assert len(panels(plasma)) == (0 if how == "quitar" else 2), at
        plasma.tool("devolver")
        assert plasma.groups() == before, at
    assert plasma.running()


@pytest.mark.parametrize("how", ["quitar", "devolver"])
def test_a_change_made_meanwhile_is_not_lost(with_backup: Plasma, how: str) -> None:
    plasma = with_backup
    if how == "devolver":
        plasma.tool("quitar")
    sed = f"sed -i s/mía.jpg/mía-$AT.jpg/ '{plasma.applets}'"
    intruder = [sys.executable, "-B", "-c", INTRUDER, str(TOOL), how]
    # En la primera escritura con plasmashell parado y en las siguientes.
    changed = 0
    for at in range(4, 14):
        result = plasma.attempt(
            *intruder, "--carpeta", str(plasma.backup), AT=str(at),
            INTRUDER=f"pgrep -x plasmashell >/dev/null || {sed}",
        )  # fmt: skip
        assert result.returncode == 0, result.stderr
        assert len(panels(plasma)) == (0 if how == "quitar" else 2)
        text = plasma.applets.read_text(encoding="utf-8")
        changed += f"mía-{at}.jpg" in text
        plasma.edit(text.partition("Image=")[2].partition("\n")[0], "file:///mía.jpg")
        plasma.tool("devolver" if how == "quitar" else "quitar")
    assert changed


def test_the_rescue_timer_is_renewed(with_backup: Plasma) -> None:
    plasma = with_backup
    order = plasma.base / "systemctl.log"
    write_executable(
        plasma.base.parent / "bin/systemd-run", f'#!/bin/sh\necho RUN >> "{order}"\n'
    )
    order.unlink()
    plasma.tool("quitar")
    log = order.read_text().splitlines()
    run = log.index("RUN")
    timer = "stop caparazon-plasmashell.timer"
    # Fuera el de antes, el nuevo antes de parar, y fuera cuando ya arrancó.
    assert log[run - 1] == timer
    assert log.index("stop plasma-plasmashell.service") > run
    assert timer in log[log.index("start plasma-plasmashell.service") :]


def test_the_kept_copy_brings_back_lost_panels(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    bounded(plasma.environ, str(INSTALLER), "desinstalar")
    [kept] = plasma.backup.parent.glob("backup-*/paneles/devueltos-*.json")
    command = [
        sys.executable, "-B", str(kept.with_name("paneles.py")),
        "devolver", "--copia", kept.name,
    ]  # fmt: skip
    # Si ya están, no los repite.
    bounded(plasma.environ, *command)
    assert plasma.groups() == before
    # Perdidos sin que conste en ningún sitio.
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import paneles, pathlib; "
        "a, b = map(pathlib.Path, sys.argv[2:]); "
        "_, r = paneles.separar(a.read_text(), b.read_text()); "
        "a.write_text(r['appletsrc']); b.write_text(r['plasmashellrc'])"
    )
    plasma.systemctl("stop", "plasma-plasmashell.service")
    paths = [str(TOOL.parent), str(plasma.applets), str(plasma.views)]
    bounded(plasma.environ, sys.executable, "-B", "-c", code, *paths)
    plasma.systemctl("start", "plasma-plasmashell.service")
    assert panels(plasma) == []

    bounded(plasma.environ, *command)

    assert plasma.groups() == before


# Los que pone Plasma de fábrica: los mismos números y otro contenido.
FACTORY = """[Containments][1]
formfactor=0
location=0
plugin=org.kde.plasma.folder

[Containments][2]
formfactor=2
lastScreen=0
location=4
plugin=org.kde.panel

[Containments][2][Applets][3]
plugin=org.kde.plasma.kickoff
"""


@pytest.mark.parametrize("empty", [False, True])
def test_factory_panels_do_not_pass_for_the_saved_ones(
    plasma: Plasma, *, empty: bool
) -> None:
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    plasma.systemctl("stop", "plasma-plasmashell.service")
    factory = FACTORY.partition("[Containments][2][Applets]")[0] if empty else FACTORY
    plasma.applets.write_text(factory, encoding="utf-8")
    plasma.systemctl("start", "plasma-plasmashell.service")

    result = plasma.attempt(str(INSTALLER), "desinstalar")

    # Hay barra, así que se desinstala; pero ni se mezclan ni se pierden.
    assert result.returncode == 0, result.stderr
    assert "han vuelto" not in result.stdout
    assert panels(plasma) == ["[Containments][2]"]
    [kept] = plasma.backup.parent.glob("backup-*/paneles/devueltos-*.json")
    script = kept.with_name("paneles.py")
    assert f"{script} devolver --copia {kept.name} --forzar" in result.stdout
    # Sin --forzar tampoco se calla.
    command = [sys.executable, "-B", str(script), "devolver", "--copia", kept.name]
    again = plasma.attempt(*command)
    assert "--forzar" in again.stderr
    assert panels(plasma) == ["[Containments][2]"]

    bounded(plasma.environ, *command, "--forzar")

    assert len(panels(plasma)) == 3
    text = plasma.applets.read_text(encoding="utf-8")
    assert "launchers=applications:org.kde.dolphin.desktop" in text
    assert kept.exists()
    # Repetirlo no los duplica.
    [last] = sorted(kept.parent.glob("devueltos-*.json"))[-1:]
    bounded(plasma.environ, *command[:-1], last.name, "--forzar")
    assert len(panels(plasma)) == 3


def test_a_new_removal_keeps_the_doubtful_copy(with_backup: Plasma) -> None:
    """Un corte al quitar, otros paneles con los mismos números y otra vez."""
    plasma = with_backup
    cutter = [sys.executable, "-B", "-c", CUTTER, str(TOOL), "quitar"]
    plasma.attempt(*cutter, "--carpeta", str(plasma.backup), CUT="14")
    assert (plasma.backup / "paneles/guardado.json").exists()
    plasma.systemctl("stop", "plasma-plasmashell.service")
    plasma.applets.write_text(FACTORY, encoding="utf-8")
    plasma.systemctl("start", "plasma-plasmashell.service")

    plasma.tool("quitar")

    kept = [path.read_text() for path in (plasma.backup / "paneles").glob("*.json")]
    assert any("org.kde.dolphin.desktop" in text for text in kept)


def test_a_file_system_without_locks_is_not_a_busy_one(plasma: Plasma) -> None:
    bounded(plasma.environ, str(INSTALLER))
    code = (
        "import fcntl, runpy, sys\n"
        "def flock(*_): raise OSError(9, 'Bad file descriptor')\n"
        "fcntl.flock = flock\n"
        "sys.argv = sys.argv[1:]\n"
        f"sys.path.insert(0, {str(TOOL.parent)!r})\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    folder = ["--carpeta", str(plasma.backup)]
    python = [sys.executable, "-B", "-c", code]
    result = plasma.attempt(*python, str(TOOL), "quitar", *folder)
    assert result.returncode == 0, result.stderr
    assert "sin cerrojo" in result.stderr
    assert panels(plasma) == []
    write_executable(
        plasma.base.parent / "bin/flock", "#!/bin/sh\necho 'Bad file' >&2\nexit 65\n"
    )
    result = plasma.attempt("sh", str(plasma.backup / "recuperar.sh"))
    assert result.returncode == 0, result.stderr
    assert len(panels(plasma)) == 2


# --- siempre hay una barra ---------------------------------------------------


def test_a_reinstall_without_caparazon_returns_the_panels(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    broken = plasma.base / "caparazon-no-arranca"
    broken.touch()

    result = plasma.attempt(str(INSTALLER))

    assert "se han devuelto los paneles" in result.stderr
    assert plasma.groups() == before
    # La elección sigue en pie para cuando se arregle.
    broken.unlink()
    bounded(plasma.environ, str(INSTALLER))
    assert panels(plasma) == []
    bounded(plasma.environ, str(INSTALLER), "desinstalar")
    assert plasma.groups() == before


def test_systemd_returns_the_panels_when_the_shell_fails(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    units = plasma.home / ".config/systemd/user"
    shell = (units / "caparazon-shell.service").read_text(encoding="utf-8")
    assert "OnFailure=caparazon-paneles.service" in shell
    settings = dict(line.split("=", 1) for line in shell.splitlines() if "=" in line)
    # Con todos los reintentos seguidos se agota el límite dentro del plazo.
    burst = int(settings["StartLimitBurst"])
    restart = int(settings["RestartSec"])
    assert burst * (40 + restart) < int(settings["StartLimitIntervalSec"])
    rescue = (units / "caparazon-paneles.service").read_text(encoding="utf-8")
    assert "@" not in rescue
    script = plasma.backup / "paneles/paneles.py"
    assert f'python3 -B "{script}" rescatar' in rescue
    command = [sys.executable, "-B", str(script), "rescatar"]

    # Un fallo suelto del que se recupera no cambia nada.
    bounded(plasma.environ, *command)
    assert panels(plasma) == []
    (plasma.base / "caparazon-no-arranca").touch()
    result = plasma.attempt(*command)

    assert "se han devuelto los paneles" in result.stderr
    assert plasma.running()
    assert plasma.groups() == before
    bounded(plasma.environ, str(INSTALLER), "desinstalar")
    assert not (units / "caparazon-paneles.service").exists()


# --- lo que cambia el usuario después de un corte ----------------------------


@pytest.mark.parametrize("how", ["quitar", "devolver"])
def test_a_cut_and_an_edited_panel_do_not_duplicate_it(
    with_backup: Plasma, how: str
) -> None:
    plasma = with_backup
    original = plasma.applets.read_text(encoding="utf-8")
    views = plasma.views.read_text(encoding="utf-8")
    cutter = [sys.executable, "-B", "-c", CUTTER, str(TOOL), how]
    edited = 0
    for cut in range(200):
        if how == "devolver":
            plasma.tool("quitar")
        result = plasma.attempt(
            *cutter, "--carpeta", str(plasma.backup), CUT=str(cut)
        )
        if result.returncode == 0:
            break
        plasma.systemctl("start", "plasma-plasmashell.service")
        gone = "[Containments][2][Applets][3]\nplugin=org.kde.plasma.kickoff\n"
        if panels(plasma):
            plasma.edit(gone, "")
            edited += 1
        plasma.tool("devolver")
        assert panels(plasma) == ["[Containments][2]", "[Containments][30]"], cut
        plasma.systemctl("stop", "plasma-plasmashell.service")
        plasma.applets.write_text(original, encoding="utf-8")
        plasma.views.write_text(views, encoding="utf-8")
        plasma.systemctl("start", "plasma-plasmashell.service")
    assert edited > 3


def test_a_manual_return_is_remembered(plasma: Plasma) -> None:
    before = plasma.groups()
    bounded(plasma.environ, str(INSTALLER), "--sin-panel-plasma")
    script = str(plasma.backup / "paneles/paneles.py")
    bounded(plasma.environ, sys.executable, "-B", script, "devolver")

    bounded(plasma.environ, str(INSTALLER))

    assert plasma.groups() == before
    assert "apartar" not in bounded(plasma.environ, str(INSTALLER), "desinstalar")
