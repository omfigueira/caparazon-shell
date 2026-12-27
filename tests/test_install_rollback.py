"""Contrato: el instalador comprueba antes de tocar y sabe deshacerlo todo."""

from __future__ import annotations

import importlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_theme_install_contract import (
    make_fake_engine,
    make_fake_matugen,
    run_git,
)

pytestmark = pytest.mark.needs_sandbox

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = REPOSITORY_ROOT / "install.sh"
SHORTCUTS = (
    "[kwin]\n"
    "Overview=Meta+W,Meta+W,Vista general\n"
    "\n"
    "[plasmashell]\n"
    "activate application launcher=Meta\\tAlt+F1,Meta\\tAlt+F1,Lanzador\n"
    "clear-history=none,none,Limpiar\n"
    "\n"
    "[services][otra.desktop]\n"
    "_launch=Ctrl+Alt+T\n"
)
META = [16777250, 0, 0, 0]
ALT_F1 = [150994992, 0, 0, 0]

# KGlobalAccel de mentira: guarda en un JSON las teclas del lanzador.
FAKE_GDBUS = """#!/usr/bin/env python3
import ast, json, os, sys
state = os.environ["FAKE_KGLOBALACCEL"]
keys = json.load(open(state))
line = " ".join(sys.argv[1:])
with open(state + ".log", "a") as log:
    log.write(line + "\\n")
if "setShortcutKeys" in line:
    keys = [list(group[0]) for group in ast.literal_eval(sys.argv[-2])]
    json.dump(keys, open(state, "w"))
if "hortcutKeys" in line:
    print("([" + ", ".join(f"({key},)" for key in keys) + ",],)")
"""

FAKE_TOOL = """#!/bin/sh
echo "$0 $*" >> "{log}"
case "$1" in --version) echo "{name} {version}" ;; esac
"""


def write_executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def fake_tool(folder: Path, name: str, version: str) -> Path:
    """Programa que apunta cada llamada y responde a --version."""
    body = FAKE_TOOL.format(log=folder / f"{name}.log", name=name, version=version)
    return write_executable(folder / name, body)


def snapshot(home: Path) -> dict[str, tuple[str, int, str]]:
    """Todo el árbol: tipo, permisos y contenido. Incluye las carpetas vacías."""
    tree = {}
    for path in sorted(home.rglob("*")):
        name = str(path.relative_to(home))
        if path.is_symlink():
            tree[name] = ("enlace", 0, str(path.readlink()))
        elif path.is_dir():
            tree[name] = ("carpeta", 0, "")
        elif not path.is_file():
            # Leer un FIFO sin nadie al otro lado bloquearía la prueba.
            tree[name] = ("especial", path.stat().st_mode, "")
        else:
            mode = stat.S_IMODE(path.stat().st_mode)
            tree[name] = ("archivo", mode, path.read_bytes().hex())
    return tree


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fill_home(home: Path) -> None:
    """HOME con configuración propia en los sitios que toca el instalador."""
    config = home / ".config"
    write(config / "kglobalshortcutsrc", SHORTCUTS)
    (config / "kglobalshortcutsrc").chmod(0o600)
    write(config / "kdeglobals", "[General]\nAccentColor=1,2,3\n")
    write(config / "gtk-3.0" / "colors.css", "/* mis colores */\n")
    write(config / "gtk-3.0" / "settings.ini", "[Settings]\n")
    write(config / "autostart" / "otra.desktop", "[Desktop Entry]\n")
    write(config / "systemd" / "user" / "mia.service", "[Service]\n")
    write(config / "BraveSoftware/Brave-Browser/Default/Preferences", "{}")
    write(home / ".local" / "share" / "applications" / "mia.desktop", "mia\n")
    # Choca con un nombre del instalador: es del usuario y tiene que volver.
    write_executable(home / ".local/bin/caparazon-wm", "#!/bin/sh\necho mio\n")
    (home / ".local/bin/accent-theme").symlink_to("/opt/otro/accent-theme")


@pytest.fixture
def environ(tmp_path: Path) -> dict[str, str]:
    """Entorno de Plasma con HOME lleno y KGlobalAccel falso."""
    home = tmp_path / "home"
    home.mkdir()
    fill_home(home)
    state = tmp_path / "kglobalaccel.json"
    state.write_text(json.dumps([ALT_F1, META]), encoding="utf-8")
    fake_bin = tmp_path / "bin"
    write_executable(fake_bin / "gdbus", FAKE_GDBUS)
    # systemd de mentira: sólo apunta lo que se le pide.
    write_executable(
        fake_bin / "systemctl", f'#!/bin/sh\necho "$*" >> {tmp_path}/systemctl.log\n'
    )
    # El índice de aplicaciones de KDE es una caché suya: aquí estorba.
    write_executable(fake_bin / "kbuildsycoca6", "#!/bin/sh\n")
    release = tmp_path / "os-release"
    release.write_text('ID=fedora\nVERSION_ID="44"\n', encoding="utf-8")
    return {
        "HOME": str(home),
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus",
        "ACCENT_THEME_REPO": str(make_fake_engine(tmp_path)),
        "CAPARAZON_COMPOSITOR": "kde",
        "CAPARAZON_SKIP_VERSION_CHECK": "1",
        "CAPARAZON_OS_RELEASE": str(release),
        "MATUGEN": str(make_fake_matugen(tmp_path)),
        "FAKE_KGLOBALACCEL": str(state),
    }


def run(
    environ: dict[str, str], *arguments: str, installer: Path = INSTALLER
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(installer), *arguments],
        input="",
        capture_output=True,
        text=True,
        env=environ,
        timeout=300,
        check=False,
    )


def install(environ: dict[str, str], *arguments: str) -> str:
    result = run(environ, *arguments)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def live_keys(environ: dict[str, str]) -> list[list[int]]:
    state = Path(environ["FAKE_KGLOBALACCEL"])
    return sorted(json.loads(state.read_text(encoding="utf-8")))


# --- comprobaciones previas --------------------------------------------------


def with_versions(
    environ: dict[str, str], tmp_path: Path, *, quickshell: str, matugen: str
) -> dict[str, str]:
    """Quita los atajos de prueba: programas del sistema con esas versiones."""
    folder = tmp_path / "bin"
    fake_tool(folder, "quickshell", quickshell)
    fake_tool(folder, "matugen", matugen)
    kept = dict(environ)
    del kept["CAPARAZON_SKIP_VERSION_CHECK"], kept["MATUGEN"]
    return kept


def test_only_system_matugen_3_aborts_without_touching_home(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    real = with_versions(environ, tmp_path, quickshell="0.3.2", matugen="3.1.0")

    result = run(real, "instalar")

    assert result.returncode != 0
    assert snapshot(home) == before
    assert "3.1.0" in result.stderr
    assert str(home / ".local/share/caparazon/bin/matugen") in result.stderr
    assert "No actualices el matugen del sistema" in result.stderr
    # Nunca se propone subir el paquete del sistema.
    assert "dnf install matugen" not in result.stderr
    assert "dnf upgrade matugen" not in result.stderr


def test_private_matugen_4_works_beside_the_system_one(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    private = home / ".local/share/caparazon/bin"
    fake_tool(private, "matugen", "4.2.0")
    before = snapshot(home)
    real = with_versions(environ, tmp_path, quickshell="0.3.2", matugen="3.1.0")

    install(real, "instalar")

    wrapper = (home / ".local/bin/accent-theme").read_text(encoding="utf-8")
    unit = home / ".config/systemd/user/accent-theme.service"
    assert f"MATUGEN={private}/matugen" in wrapper
    assert f"MATUGEN={private}/matugen" in unit.read_text(encoding="utf-8")
    # Al del sistema, como mucho, se le pregunta la versión.
    log = tmp_path / "bin" / "matugen.log"
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    assert all(call.endswith(" --version") for call in calls)
    assert not (home / ".local/bin/matugen").exists()
    # El binario privado lo puso el usuario: desinstalar lo respeta.
    install(real, "desinstalar")
    (private / "matugen.log").unlink()
    assert snapshot(home) == before


def test_the_wrapper_refuses_to_fall_back_to_another_matugen(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    install(environ, "instalar")
    Path(environ["MATUGEN"]).unlink()

    result = subprocess.run(  # noqa: S603
        [str(tmp_path / "home/.local/bin/accent-theme"), "generate"],
        capture_output=True,
        text=True,
        env=environ,
        check=False,
    )

    assert result.returncode == 78


def test_an_old_quickshell_aborts_and_suggests_a_contained_copr(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    before = snapshot(tmp_path / "home")
    real = with_versions(environ, tmp_path, quickshell="0.2.1", matugen="4.2.0")

    result = run(real, "instalar")

    assert result.returncode != 0
    assert snapshot(tmp_path / "home") == before
    assert "dnf copr enable duxlabs/dux-repo" in result.stderr
    assert "dnf install quickshell\n" in result.stderr
    assert "dnf copr disable duxlabs/dux-repo" in result.stderr
    assert "apt" not in result.stderr


def test_every_problem_is_reported_at_once_with_apt_hints(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    real = with_versions(environ, tmp_path, quickshell="0.2.1", matugen="3.1.0")
    Path(real["CAPARAZON_OS_RELEASE"]).write_text("ID=pika\n", encoding="utf-8")

    result = run(real, "instalar")

    assert "apt install quickshell" in result.stderr
    assert "matugen 4.0" in result.stderr
    assert "dnf" not in result.stderr


@pytest.mark.parametrize(
    ("system", "hints"),
    [
        ("fedora", {"sudo dnf install ddcutil"}),
        ("cachyos", {"sudo apt install ddcutil", "sudo pacman -S ddcutil"}),
    ],
)
def test_a_missing_ddcutil_only_warns(
    tmp_path: Path, environ: dict[str, str], system: str, hints: set[str]
) -> None:
    """Sin ddcutil sólo se pierde el brillo externo: se avisa y se sigue."""
    before = snapshot(tmp_path / "home")
    Path(environ["CAPARAZON_OS_RELEASE"]).write_text(f"ID={system}\n", encoding="utf-8")
    # El PATH de siempre, pero sin ddcutil aunque el sistema lo tenga.
    tools = tmp_path / "sin-ddcutil"
    tools.mkdir()
    for folder in environ["PATH"].split(":"):
        for tool in Path(folder).glob("*"):
            link = tools / tool.name
            if tool.name != "ddcutil" and not link.is_symlink():
                link.symlink_to(tool)
    environ["PATH"] = str(tools)

    plan = install(environ, "--simular")
    assert "falta ddcutil" in plan
    assert {
        command
        for command in (
            "sudo dnf install ddcutil",
            "sudo apt install ddcutil",
            "sudo pacman -S ddcutil",
        )
        if command in plan
    } == hints
    assert snapshot(tmp_path / "home") == before

    assert "falta ddcutil" in install(environ, "instalar")


def test_an_unknown_engine_aborts_without_touching_home(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    """Si el motor renombra lo que se anula, no se ejecuta: falla cerrado."""
    before = snapshot(tmp_path / "home")
    engine = Path(environ["ACCENT_THEME_REPO"])
    generation = engine / "src" / "accent_theme" / "generation.py"
    source = generation.read_text(encoding="utf-8")
    generation.write_text(
        source.replace("apply_app_integrations", "apply_everything"), encoding="utf-8"
    )
    identity = ("-c", "user.email=a@b.test", "-c", "user.name=x")
    run_git(engine, *identity, "commit", "-qam", "renombra")

    result = run(environ, "instalar")

    assert result.returncode != 0
    assert "apply_app_integrations" in result.stderr
    assert snapshot(tmp_path / "home") == before


def test_a_failure_halfway_is_undone(tmp_path: Path, environ: dict[str, str]) -> None:
    before = snapshot(tmp_path / "home")
    engine = Path(environ["ACCENT_THEME_REPO"])
    generation = engine / "src" / "accent_theme" / "generation.py"
    source = generation.read_text(encoding="utf-8")
    generation.write_text(
        source.replace("    _sync_kde(paths)\n", "    _sync_kde(paths)\n    1 / 0\n"),
        encoding="utf-8",
    )
    identity = ("-c", "user.email=a@b.test", "-c", "user.name=x")
    run_git(engine, *identity, "commit", "-qam", "rompe")

    result = run(environ, "instalar")

    assert result.returncode != 0
    assert "se deshace" in result.stderr
    assert snapshot(tmp_path / "home") == before
    assert live_keys(environ) == sorted([META, ALT_F1])


# --- ida y vuelta ------------------------------------------------------------


@pytest.mark.parametrize("scope", [(), ("--tema-apps",)], ids=["minimo", "apps"])
def test_install_and_uninstall_leave_home_as_it_was(
    tmp_path: Path, environ: dict[str, str], scope: tuple[str, ...]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)

    install(environ, "instalar", *scope)
    installed = snapshot(home)
    assert installed != before
    assert live_keys(environ) == [ALT_F1]
    # Una actualización no puede pisar los originales ya guardados.
    install(environ, "instalar")
    install(environ, "desinstalar")

    # Las integraciones del motor falso dejan un rastro propio en apps.
    for trace in home.glob("integracion-*"):
        trace.unlink()
    assert snapshot(home) == before
    assert live_keys(environ) == sorted([META, ALT_F1])


def test_the_wm_command_runs_updates_and_leaves_no_trace(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    library = home / ".local/lib/caparazon-wm"
    cache = library / "__pycache__"
    command = str(home / ".local/bin/caparazon-wm")

    install(environ, "instalar")
    bounded(environ, command, "detect")
    assert list(cache.glob("caparazon_wm.*.pyc"))
    # Instalado no hay repositorio encima: la plantilla sale de la shell activa.
    code = "import caparazon_wm as wm; print(wm._kwin_window_action_script())"
    script = bounded(
        environ | {"PYTHONPATH": str(library)}, sys.executable, "-c", code
    )
    shell = home / ".config/quickshell/caparazon"
    assert script.strip() == str(shell / "modules/bar/KWinWindowAction.js")

    # Actualizar no deja el bytecode de la versión anterior.
    update = install(environ, "instalar")
    assert not cache.exists()
    bounded(environ, command, "detect")
    assert cache.is_dir()

    assert "apartar" not in update + install(environ, "desinstalar")
    assert snapshot(home) == before


def test_the_default_scope_only_colours_caparazon(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"

    install(environ, "instalar")

    assert (home / ".cache/caparazon/colors.json").is_file()
    assert not list(home.glob("integracion-*"))
    gtk = home / ".config/gtk-3.0/colors.css"
    assert gtk.read_text(encoding="utf-8") == "/* mis colores */\n"


def test_foreign_registrations_are_kept_but_not_generated(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    """Un motor que el usuario ya usaba conserva sus registros intactos."""
    home = tmp_path / "home"
    descriptor = home / ".config/accent-theme/templates.d/otra.toml"
    write(home / "otra.tpl", "x")
    write(
        descriptor,
        f'name = "otra"\ninput_path = "{home}/otra.tpl"\n'
        f'output_path = "{home}/otra.css"\n',
    )

    install(environ, "instalar")

    assert descriptor.is_file()
    assert not (home / "otra.css").exists()


def test_the_app_scope_is_opt_in_remembered_and_reversible(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    gtk = home / ".config/gtk-3.0/colors.css"

    install(environ, "instalar", "--tema-apps")
    assert gtk.read_text(encoding="utf-8") == "generado"
    assert (home / "integracion-apps").exists()

    # El actualizador llama a install.sh sin opciones.
    gtk.unlink()
    install(environ)
    assert gtk.read_text(encoding="utf-8") == "generado"

    install(environ, "--solo-caparazon")
    assert gtk.read_text(encoding="utf-8") == "/* mis colores */\n"


def test_app_files_changed_later_are_not_overwritten(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    gtk = home / ".config/gtk-3.0/colors.css"
    install(environ, "instalar", "--tema-apps")
    gtk.write_text("/* nuevo */\n", encoding="utf-8")

    output = install(environ, "desinstalar")

    assert gtk.read_text(encoding="utf-8") == "/* nuevo */\n"
    assert "cambió después" in output
    saved = list((home / ".local/share/caparazon").glob("backup-*/archivos/*colors*"))
    assert [path.read_text(encoding="utf-8") for path in saved] == [
        "/* mis colores */\n"
    ]


def test_brave_preferences_are_copied_but_never_restored(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    preferences = home / ".config/BraveSoftware/Brave-Browser/Default/Preferences"
    install(environ, "instalar", "--tema-apps")
    preferences.write_text('{"otro": 1}', encoding="utf-8")

    output = install(environ, "desinstalar")

    assert preferences.read_text(encoding="utf-8") == '{"otro": 1}'
    assert "no se restaura sola" in output
    saved = home.glob(".local/share/caparazon/backup-*/archivos/*Preferences")
    assert [path.read_text(encoding="utf-8") for path in saved] == ["{}"]


def test_the_watcher_regenerates_through_the_wrapper(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    install(environ, "instalar")
    wrapper = tmp_path / "home/.local/bin/accent-theme"

    result = subprocess.run(  # noqa: S603
        [str(wrapper), "watch"],
        capture_output=True,
        text=True,
        env=environ,
        check=True,
    )

    assert json.loads(result.stdout) == [str(wrapper), "generate"]


# --- atajos ------------------------------------------------------------------


def test_a_launcher_shortcut_changed_later_is_respected(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    file = tmp_path / "home/.config/kglobalshortcutsrc"
    install(environ, "instalar")
    contents = file.read_text(encoding="utf-8")
    file.write_text(
        contents.replace("launcher=Alt+F1,", "launcher=Ctrl+Space,"), encoding="utf-8"
    )
    chosen = [[67108896, 0, 0, 0]]
    Path(environ["FAKE_KGLOBALACCEL"]).write_text(json.dumps(chosen), encoding="utf-8")

    install(environ, "desinstalar")

    after = file.read_text(encoding="utf-8")
    assert after == SHORTCUTS.replace("launcher=Meta\\tAlt+F1,", "launcher=Ctrl+Space,")
    assert live_keys(environ) == chosen


def test_meta_given_to_another_action_is_respected(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    file = tmp_path / "home/.config/kglobalshortcutsrc"
    install(environ, "instalar")
    contents = file.read_text(encoding="utf-8")
    file.write_text(contents.replace("=Meta+W,", "=Meta,"), encoding="utf-8")

    output = install(environ, "desinstalar")

    after = file.read_text(encoding="utf-8")
    assert "Overview=Meta," in after
    assert "launcher=Alt+F1," in after
    assert "Overview" in output
    assert live_keys(environ) == [ALT_F1]


def test_an_update_does_not_take_meta_again(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    file = tmp_path / "home/.config/kglobalshortcutsrc"
    install(environ, "instalar")
    contents = file.read_text(encoding="utf-8")
    chosen = contents.replace("_launch=Meta\n", "_launch=Meta+Space\n")
    file.write_text(chosen, encoding="utf-8")

    install(environ, "instalar")

    assert file.read_text(encoding="utf-8") == chosen


# --- simulación --------------------------------------------------------------


def test_the_dry_run_writes_nothing_and_lists_every_change(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)

    plan = install(environ, "--simular")

    assert snapshot(home) == before
    assert live_keys(environ) == sorted([META, ALT_F1])
    assert not (tmp_path / "systemctl.log").exists()
    assert "caparazon-shell.service" in plan
    assert "accent-theme.service" in plan
    listed = [
        str(Path(word).relative_to(home))
        for word in plan.split()
        if word.startswith(str(home))
    ]

    install(environ, "instalar")

    after = snapshot(home)
    changed = {
        name
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
        and "carpeta" not in (before.get(name) or after[name])
    }
    missing = {
        name
        for name in changed
        if not any(name == path or name.startswith(path + "/") for path in listed)
    }
    assert not missing


def test_the_uninstall_dry_run_writes_nothing(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    install(environ, "instalar")
    before = snapshot(tmp_path / "home")

    plan = install(environ, "desinstalar", "--simular")

    assert snapshot(tmp_path / "home") == before
    assert live_keys(environ) == [ALT_F1]
    assert "caparazon-wm" in plan


# --- restos ------------------------------------------------------------------


def test_uninstall_clears_private_caches_and_keeps_settings(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    install(environ, "instalar")
    write(home / ".cache/caparazon/clipboard-history.json", '["secreto"]')
    write(home / ".cache/caparazon/calendar/uno.ics", "x")
    write(home / ".config/caparazon/calendar.json", "{}")

    output = install(environ, "desinstalar")

    assert not (home / ".cache/caparazon").exists()
    assert not (home / ".config/systemd/user/caparazon-shell.service.d").exists()
    assert (home / ".config/caparazon/calendar.json").is_file()
    assert str(home / ".config/caparazon") in output


def test_purge_also_removes_the_shell_settings(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    write(home / ".config/caparazon/calendar.json", "{}")
    write(home / ".config/caparazon-shell/meters.json", "{}")

    install(environ, "desinstalar", "--purgar")

    assert snapshot(home) == before


def test_uninstall_stops_only_its_own_processes(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    install(environ, "instalar")
    daemon = tmp_path / "home/.local/bin/ezku-desktops-daemon.py"
    body = "import time\ntime.sleep(60)\n"
    daemon.write_text(body, encoding="utf-8")
    copy = tmp_path / "ezku-desktops-daemon.py"
    copy.write_text(body, encoding="utf-8")
    own = subprocess.Popen([sys.executable, str(daemon)])  # noqa: S603
    foreign = subprocess.Popen([sys.executable, str(copy)])  # noqa: S603
    reader = subprocess.Popen(["tail", "-f", str(daemon)])  # noqa: S603, S607
    try:
        time.sleep(0.3)
        install(environ, "desinstalar")

        assert own.wait(timeout=5) != 0
        assert foreign.poll() is None
        assert reader.poll() is None
    finally:
        for process in (own, foreign, reader):
            process.kill()
            process.wait()


def test_uninstall_unloads_the_kwin_script(environ: dict[str, str]) -> None:
    install(environ, "instalar")
    install(environ, "desinstalar")

    log = Path(environ["FAKE_KGLOBALACCEL"] + ".log").read_text(encoding="utf-8")
    assert "org.kde.kwin.Scripting.unloadScript ezkudesktops" in log


# --- señales -----------------------------------------------------------------

# Se carga en cada Python del instalador que no use -I: cuenta los cambios de
# disco y, al llegar al pedido, mata a todo el grupo como un corte de luz.
CUTTER = """
import os, signal, sys
EVENTS = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.symlink", "os.chmod"}
FILE, LIMIT = os.environ["CUT_FILE"], int(os.environ["CUT_AT"])

def hook(event, args):
    if event not in EVENTS:
        return
    descriptor = os.open(FILE, os.O_RDWR | os.O_APPEND | os.O_CREAT)
    os.write(descriptor, b".")
    size = os.fstat(descriptor).st_size
    os.close(descriptor)
    if size == LIMIT:
        os.killpg(0, signal.SIGKILL)

if sys.argv[0] != "-c":
    sys.addaudithook(hook)
"""


def spawn(environ: dict[str, str], *arguments: str) -> subprocess.Popen[str]:
    """Instalador en su propio grupo, como lo lanzaría una terminal."""
    return subprocess.Popen(  # noqa: S603
        # Lanzado en segundo plano, pytest hereda SIGINT ignorada, y bash no
        # puede atrapar una señal que ya venía ignorada.
        ["env", "--default-signal=INT", str(INSTALLER), *arguments],  # noqa: S607
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=environ,
        start_new_session=True,
    )


def with_pause(environ: dict[str, str], tmp_path: Path, when: str) -> Path:
    """systemctl se detiene un momento en esa orden y deja una marca."""
    mark = tmp_path / "en-pausa"
    write_executable(
        tmp_path / "bin" / "systemctl",
        f'#!/bin/sh\ncase "$*" in *"{when}"*) : > "{mark}"; sleep 1 ;; esac\n',
    )
    return mark


def wait_for(path: Path) -> None:
    limit = time.monotonic() + 30
    while not path.exists():
        assert time.monotonic() < limit, f"no llegó a {path}"
        time.sleep(0.01)


@pytest.mark.parametrize("name", ["INT", "TERM", "HUP"])
def test_a_signal_during_the_first_install_is_undone(
    tmp_path: Path, environ: dict[str, str], name: str
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    mark = with_pause(environ, tmp_path, "enable --now caparazon-shell")
    number = signal.Signals[f"SIG{name}"]
    process = spawn(environ, "instalar")
    wait_for(mark)

    os.killpg(process.pid, number)
    output, _ = process.communicate(timeout=60)

    assert process.returncode == 128 + number, output
    assert "se deshace" in output
    assert snapshot(home) == before
    assert live_keys(environ) == sorted([META, ALT_F1])


def test_a_second_signal_does_not_cut_the_undo(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    mark = with_pause(environ, tmp_path, "caparazon-shell.service")
    process = spawn(environ, "instalar")
    wait_for(mark)
    os.killpg(process.pid, signal.SIGTERM)
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP) * 5:
        time.sleep(0.15)
        if process.poll() is None:
            os.killpg(process.pid, number)

    output, _ = process.communicate(timeout=60)

    assert process.returncode == 128 + signal.SIGTERM, output
    assert snapshot(home) == before


def test_a_signal_during_an_update_explains_how_to_recover(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    mark = with_pause(environ, tmp_path, "enable --now caparazon-shell")
    process = spawn(environ, "instalar")
    wait_for(mark)

    os.killpg(process.pid, signal.SIGINT)
    output, _ = process.communicate(timeout=60)

    assert process.returncode == 128 + signal.SIGINT, output
    assert "./install.sh desinstalar" in output
    assert (home / ".config/quickshell/caparazon/shell.qml").is_file()
    install(environ, "desinstalar")
    assert snapshot(home) == before


def test_any_cut_is_recovered_by_uninstalling(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    """Cortes en seco repartidos por la instalación y la desinstalación."""
    home, installed = tmp_path / "home", tmp_path / "instalado"
    keys = Path(environ["FAKE_KGLOBALACCEL"])
    before = snapshot(home)
    counter = tmp_path / "cambios"
    write(tmp_path / "corte" / "sitecustomize.py", CUTTER)
    cutting = environ | {
        "PYTHONPATH": str(tmp_path / "corte"),
        "CUT_FILE": str(counter),
        "CUT_AT": "0",
    }

    def count(command: str) -> int:
        counter.unlink(missing_ok=True)
        install(cutting, command)
        return counter.stat().st_size

    def cut_and_recover(command: str, *, at: int = 0, after: float = 0) -> None:
        counter.unlink(missing_ok=True)
        process = spawn(cutting | {"CUT_AT": str(at)}, command)
        if after:
            time.sleep(after)
            os.killpg(process.pid, signal.SIGKILL)
        output, _ = process.communicate(timeout=60)
        assert process.returncode == -signal.SIGKILL, output
        where = f"{command}: cambio {at}, segundo {after:.2f}"
        output = install(environ, "desinstalar")
        assert snapshot(home) == before, where + "\n" + output
        assert live_keys(environ) == sorted([META, ALT_F1]), where

    started = time.monotonic()
    changes = count("instalar")
    seconds = time.monotonic() - started
    shutil.copytree(home, installed, symlinks=True)
    changes_back = count("desinstalar")
    assert snapshot(home) == before

    # El principio crea el respaldo; luego, puntos repartidos.
    points = {1 + step * (changes - 1) // 7 for step in range(8)}
    for at in sorted(points | set(range(2, 7))):
        cut_and_recover("instalar", at=at)
    # Lo que hace bash no pasa por el contador: ahí se corta por tiempo.
    for step in range(1, 7):
        cut_and_recover("instalar", after=seconds * step / 8)
    # El final es lo delicado: es cuando se borran las copias.
    points = {1 + step * (changes_back - 1) // 7 for step in range(8)}
    for at in sorted(points | set(range(changes_back - 11, changes_back + 1))):
        shutil.rmtree(home)
        shutil.copytree(installed, home, symlinks=True)
        keys.write_text(json.dumps([ALT_F1]), encoding="utf-8")
        cut_and_recover("desinstalar", at=at)


# --- sólo se borra lo apuntado -----------------------------------------------


def fill_with_lookalikes(home: Path) -> None:
    """Archivos del usuario con los nombres que usa el instalador."""
    engine = home / ".local/share/accent-theme/source"
    write_executable(engine / "install.sh", '#!/bin/sh\n: > "$HOME/ejecutado"\n')
    write(home / ".config/accent-theme/templates.d/caparazon-shell.toml", "mio")
    write(home / ".config/caparazon/notas.json", "{}")
    write(home / ".config/caparazon-shell/meters.json", "{}")
    write(home / ".config/quickshell/caparazon/shell.qml", "// mia")
    write(home / ".cache/caparazon/colors.json", "{}")


@pytest.mark.parametrize("purge", [(), ("--purgar",)], ids=["normal", "purgar"])
def test_without_a_manifest_nothing_is_removed(
    tmp_path: Path, environ: dict[str, str], purge: tuple[str, ...]
) -> None:
    home = tmp_path / "home"
    fill_with_lookalikes(home)
    before = snapshot(home)

    plan = install(environ, "desinstalar", "--simular", *purge)
    output = install(environ, "desinstalar", *purge)

    assert snapshot(home) == before
    assert live_keys(environ) == sorted([META, ALT_F1])
    assert not (tmp_path / "systemctl.log").exists()
    assert "no se quita nada" in output
    assert "no se quita nada" in plan
    assert str(home / ".local/bin/caparazon-wm") in output


def test_a_second_uninstall_changes_nothing(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    install(environ, "desinstalar")
    install(environ, "desinstalar", "--purgar")
    assert snapshot(home) == before


def test_purge_keeps_settings_older_than_the_install(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    fill_with_lookalikes(home)
    # Con un motor que no lo es, el instalador ni empieza.
    shutil.rmtree(home / ".local/share/accent-theme")
    before = snapshot(home)
    install(environ, "instalar")
    install(environ, "desinstalar", "--purgar")
    assert snapshot(home) == before


def test_a_reused_shell_keeps_the_default_folder(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    """La shell activa está en otro sitio; la de quickshell/ no es nuestra."""
    home = tmp_path / "home"
    write(home / ".config/quickshell/caparazon/shell.qml", "// otra cosa")
    write(home / "clon/shell.qml", "// activa")
    write(home / "clon/scripts/caparazon-shell", "#!/bin/sh\n")
    write(
        home / ".config/systemd/user/caparazon-shell.service",
        f"[Service]\nExecStart={home}/clon/scripts/caparazon-shell\n",
    )
    before = snapshot(home)

    assert "Reutilizando" in install(environ, "instalar")
    install(environ, "desinstalar")

    assert snapshot(home) == before


def actions(output: str) -> list[str]:
    """Líneas de acción; sin los PID, que cambian."""
    return [line for line in output.splitlines() if line.startswith("  ")]


@pytest.mark.parametrize("purge", [(), ("--purgar",)], ids=["normal", "purgar"])
def test_the_uninstall_dry_run_matches_the_real_one(
    tmp_path: Path, environ: dict[str, str], purge: tuple[str, ...]
) -> None:
    home = tmp_path / "home"
    install(environ, "instalar", "--tema-apps")
    write(home / ".config/caparazon/calendar.json", "{}")
    write(home / ".local/bin/caparazon-wm", "editado")
    write(home / ".config/kwinrc", "[NightColor]\n")
    installed = snapshot(home)

    plan = install(environ, "desinstalar", "--simular", *purge)
    assert snapshot(home) == installed
    real = install(environ, "desinstalar", *purge)

    done = real.partition("Quedan copias")[0].partition("Se conserva")[0]
    assert actions(plan) == actions(done)
    after = snapshot(home)
    saved = ".local/share/caparazon"
    gone = {
        name
        for name in installed
        if installed[name][0] != "carpeta"
        and after.get(name) != installed[name]
        and not name.startswith(saved)
    }
    listed = [
        str(Path(word).relative_to(home))
        for line in actions(plan)
        for word in line.replace("(", " ").replace(")", " ").split()
        if word.startswith(str(home))
    ]
    assert not {
        name
        for name in gone
        if not any(name == path or name.startswith(path + "/") for path in listed)
    }


# --- enlaces simbólicos ------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        ".config/kglobalshortcutsrc",
        ".config/kwinrc",
        ".config/gtk-3.0/colors.css",
        ".config/autostart/caparazon-guardian.desktop",
        ".config/systemd/user/caparazon-shell.service",
        ".config/systemd/user/accent-theme.service",
        ".config/systemd/user/caparazon-shell.service.d/scale.conf",
        ".config/caparazon/update.conf",
        ".config/caparazon/install.conf",
        ".local/share/applications/net.local.quickshell-2.desktop",
        ".local/bin/caparazon-shell-ipc",
        ".cache/caparazon/colors.json",
    ],
)
def test_a_linked_file_and_its_target_survive(
    tmp_path: Path, environ: dict[str, str], name: str
) -> None:
    home = tmp_path / "home"
    link, real = home / name, home / "dotfiles" / Path(name).name
    write(real, link.read_text(encoding="utf-8") if link.exists() else "# mio\n")
    link.unlink(missing_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(real)
    before = snapshot(home)

    install(environ, "instalar", "--tema-apps")
    if name != ".config/kglobalshortcutsrc":
        # Lo nuestro sustituye al enlace: el archivo del usuario no se toca.
        target = f"dotfiles/{real.name}"
        assert snapshot(home)[target] == before[target]
    install(environ, "instalar", "--tema-apps")
    install(environ, "desinstalar")

    for trace in home.glob("integracion-*"):
        trace.unlink()
    assert snapshot(home) == before


@pytest.mark.parametrize(
    "name",
    [
        ".config",
        ".local/bin",
        ".config/quickshell/caparazon",
        ".config/systemd/user",
        ".config/caparazon/app-theme",
        ".config/caparazon",
        ".local/share/kwin/scripts/ezkudesktops",
        ".cache/caparazon",
        ".config/accent-theme/templates/caparazon-shell",
    ],
)
def test_a_linked_folder_and_its_target_survive(
    tmp_path: Path, environ: dict[str, str], name: str
) -> None:
    home = tmp_path / "home"
    link, real = home / name, home / "dotfiles"
    if link.exists():
        link.rename(real)
    else:
        write(real / "shell.qml", "// mio\n")
        write(real / "templates/uno", "mio")
        link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(real)
    before = snapshot(home)

    install(environ, "instalar")
    install(environ, "instalar")
    install(environ, "desinstalar")

    assert snapshot(home) == before


def saved_links(home: Path) -> set[str]:
    """Destinos de los enlaces que el instalador apartó en sus respaldos."""
    saved = (home / ".local/share/caparazon").glob("backup*/editados/**/*")
    return {str(path.readlink()) for path in saved if path.is_symlink()}


@pytest.mark.parametrize(
    "name",
    [
        ".config/quickshell/caparazon/shell.qml",
        ".config/quickshell/caparazon/theme",
        ".config/quickshell/caparazon/modules/bar",
        ".config/caparazon/app-theme/templates",
        ".config/autostart/caparazon-guardian.desktop",
        ".config/systemd/user/caparazon-shell.service",
        ".config/accent-theme/templates/caparazon-shell",
        ".local/bin/accent-theme",
        ".cache/caparazon/colors.json",
        ".cache/caparazon",
    ],
)
def test_an_update_does_not_write_through_a_later_link(
    tmp_path: Path, environ: dict[str, str], name: str
) -> None:
    """El usuario enlaza algo instalado a sus dotfiles y luego actualiza."""
    home, outside = tmp_path / "home", tmp_path / "fuera"
    before = snapshot(home)
    install(environ, "instalar")
    link, real = home / name, outside / "mio"
    outside.mkdir()
    link.rename(real)
    for file in [real, *real.rglob("*")]:
        if file.is_file():
            file.write_text("MIO", encoding="utf-8")
    link.symlink_to(real)
    mine = snapshot(outside)

    output = install(environ, "instalar")

    assert snapshot(outside) == mine
    assert f"apartar    {link}" in output
    assert str(real) in saved_links(home)
    install(environ, "desinstalar")
    assert snapshot(outside) == mine
    assert str(real) in saved_links(home)
    after = snapshot(home)
    assert {key: after[key] for key in before} == before


def test_several_versions_set_aside_do_not_follow_saved_links(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home, outside = tmp_path / "home", tmp_path / "fuera"
    theme = home / ".config/quickshell/caparazon/theme"
    install(environ, "instalar")
    outside.mkdir()
    shutil.rmtree(theme)
    theme.symlink_to(outside)
    install(environ, "instalar")
    write(theme / "nuevo.qml", "// segundo")

    install(environ, "instalar")

    assert not list(outside.iterdir())
    assert str(outside) in saved_links(home)
    saved = home.glob(".local/share/caparazon/backup/editados/**/nuevo.qml")
    assert [path.read_text(encoding="utf-8") for path in saved] == ["// segundo"]


def test_reinstalling_after_a_cut_uninstall_respects_original_links(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home, outside = tmp_path / "home", tmp_path / "fuera"
    shell = home / ".config/quickshell/caparazon"
    write(outside / "shell.qml", "// mia")
    write(outside / "theme/uno.qml", "// mio")
    shell.mkdir(parents=True)
    (shell / "shell.qml").symlink_to(outside / "shell.qml")
    (shell / "theme").symlink_to(outside / "theme")
    before, mine = snapshot(home), snapshot(outside)
    install(environ, "instalar")
    # Desinstalación cortada: todo restaurado, pero el respaldo sigue ahí.
    backup = home / ".local/share/caparazon/backup"
    tool = REPOSITORY_ROOT / "integration/install/respaldo.py"
    subprocess.run(  # noqa: S603
        [sys.executable, "-B", str(tool), "--carpeta", str(backup), "restaurar"],
        env=environ,
        check=True,
        capture_output=True,
    )

    install(environ, "instalar")
    assert snapshot(outside) == mine
    install(environ, "desinstalar")

    assert snapshot(outside) == mine
    assert snapshot(home) == before


def test_an_engine_linked_later_is_not_updated(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    install(environ, "instalar")
    source = tmp_path / "home/.local/share/accent-theme/source"
    outside = tmp_path / "motor-del-usuario"
    source.rename(outside)
    source.symlink_to(outside)
    mine = snapshot(outside)
    engine = Path(environ["ACCENT_THEME_REPO"])
    write(engine / "novedad", "x")
    run_git(engine, "add", "-A")
    identity = ("-c", "user.email=a@b.test", "-c", "user.name=x")
    run_git(engine, *identity, "commit", "-qm", "novedad")

    install(environ, "instalar")
    install(environ, "desinstalar")

    assert snapshot(outside) == mine
    assert not source.is_symlink()
    assert str(outside) in saved_links(tmp_path / "home")


def test_a_linked_launcher_keeps_its_permissions(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    launcher = home / "clon/scripts/caparazon-shell"
    write(home / "clon/shell.qml", "// activa")
    write(launcher, "#!/bin/sh\n")
    write(
        home / ".config/systemd/user/caparazon-shell.service",
        f"[Service]\nExecStart={launcher}\n",
    )
    install(environ, "instalar")
    outside = tmp_path / "mio.sh"
    write(outside, "#!/bin/sh\n")
    outside.chmod(0o640)
    launcher.unlink()
    launcher.symlink_to(outside)

    install(environ, "instalar")
    assert stat.S_IMODE(outside.stat().st_mode) == 0o640
    outside.chmod(0o600)
    install(environ, "desinstalar")

    assert stat.S_IMODE(outside.stat().st_mode) == 0o600


def test_an_original_folder_replaced_by_a_later_link_comes_back(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home, outside = tmp_path / "home", tmp_path / "fuera"
    shell = home / ".config/quickshell/caparazon"
    write(shell / "shell.qml", "// mia")
    before = snapshot(home)
    install(environ, "instalar")
    shell.rename(outside)
    shell.symlink_to(outside)
    mine = snapshot(outside)

    install(environ, "desinstalar")

    assert snapshot(outside) == mine
    assert str(outside) in saved_links(home)
    after = snapshot(home)
    assert {name: after[name] for name in before} == before


def test_generating_does_not_write_through_a_later_link(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    gtk = home / ".config/gtk-3.0/colors.css"
    install(environ, "instalar", "--tema-apps")
    mine = home / "dotfiles.css"
    mine.write_text("MIO", encoding="utf-8")
    gtk.unlink()
    gtk.symlink_to(mine)

    output = install(environ, "instalar")

    assert mine.read_text(encoding="utf-8") == "MIO"
    assert gtk.read_text(encoding="utf-8") == "generado"
    assert f"apartar    {gtk}" in output
    install(environ, "desinstalar")
    assert gtk.read_text(encoding="utf-8") == "/* mis colores */\n"
    assert mine.read_text(encoding="utf-8") == "MIO"
    assert str(mine) in saved_links(home)


@pytest.mark.parametrize("folder", [False, True], ids=["archivo", "carpeta"])
@pytest.mark.parametrize("early", [False, True], ids=["actualizar", "instalar"])
def test_an_app_file_outside_home_is_skipped(
    tmp_path: Path, environ: dict[str, str], *, folder: bool, early: bool
) -> None:
    home = tmp_path / "home"
    gtk = home / ".config/gtk-3.0/colors.css"
    if not early:
        install(environ, "instalar", "--tema-apps")
    link = gtk.parent if folder else gtk
    outside = tmp_path / "fuera"
    link.rename(outside)
    link.symlink_to(outside)
    mine = outside.read_bytes() if outside.is_file() else snapshot(outside)

    result = run(environ, "instalar", "--tema-apps")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "fuera de tu carpeta personal" in result.stderr
    assert str(gtk) in result.stderr
    assert (outside.read_bytes() if outside.is_file() else snapshot(outside)) == mine
    assert str(link.readlink()) == str(outside)
    assert (home / ".cache/caparazon/colors.json").is_file()
    if early:
        install(environ, "desinstalar")
        now = outside.read_bytes() if outside.is_file() else snapshot(outside)
        assert now == mine
        assert str(link.readlink()) == str(outside)


def test_an_app_file_linked_later_is_kept(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    gtk = tmp_path / "home/.config/gtk-3.0/colors.css"
    install(environ, "instalar", "--tema-apps")
    outside = tmp_path / "colors.css"
    gtk.rename(outside)
    gtk.symlink_to(outside)

    output = install(environ, "desinstalar")

    assert str(gtk.readlink()) == str(outside)
    assert outside.read_text(encoding="utf-8") == "generado"
    assert f"conservar  {gtk}" in output


# --- respaldos dañados -------------------------------------------------------


@pytest.mark.parametrize("contents", ["", "{", "{}", "[]", "\udcff"])
def test_a_damaged_old_backup_is_skipped(
    tmp_path: Path, environ: dict[str, str], contents: str
) -> None:
    home = tmp_path / "home"
    old = home / ".local/share/caparazon/backup-20250101-000000/manifest.json"
    old.parent.mkdir(parents=True)
    old.write_bytes(contents.encode("utf-8", "surrogateescape"))
    before = snapshot(home)

    for command in ("instalar", "desinstalar"):
        result = run(environ, command)
        assert result.returncode == 0, result.stderr
        assert "Traceback" not in result.stderr
        assert str(old.parent) in result.stderr

    assert snapshot(home) == before


MANIFESTS = ("manifest.json", "manifest.copia.json")


def damage(path: Path, how: str) -> None:
    contents = path.read_bytes()
    damaged = {
        "vacio": b"",
        "truncado": contents[: len(contents) // 2],
        "sin-datos": b"{}",
        # JSON correcto con la forma de siempre, pero con otro contenido.
        "alterado": contents.replace(b'"propio"', b'"cache"', 1),
    }
    path.write_bytes(damaged[how])


@pytest.mark.parametrize("how", ["vacio", "truncado", "sin-datos", "alterado"])
@pytest.mark.parametrize("name", MANIFESTS)
def test_one_damaged_manifest_is_replaced_by_the_other(
    tmp_path: Path, environ: dict[str, str], name: str, how: str
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    damage(home / ".local/share/caparazon/backup" / name, how)

    result = run(environ, "desinstalar")

    assert result.returncode == 0, result.stderr
    assert result.stderr.count("AVISO: está dañado") == 1
    assert name in result.stderr
    assert snapshot(home) == before


def test_a_missing_manifest_is_replaced_by_its_copy(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    (home / ".local/share/caparazon/backup/manifest.json").unlink()
    # Una actualización no lo toma por una primera instalación.
    install(environ, "instalar")
    install(environ, "desinstalar")
    assert snapshot(home) == before


@pytest.mark.parametrize("how", ["vacio", "truncado", "sin-datos", "alterado"])
@pytest.mark.parametrize(
    "command",
    [("instalar",), ("desinstalar",), ("--simular",), ("desinstalar", "--simular")],
    ids="-".join,
)
def test_two_damaged_manifests_change_nothing_and_explain(
    tmp_path: Path, environ: dict[str, str], command: tuple[str, ...], how: str
) -> None:
    home = tmp_path / "home"
    install(environ, "instalar")
    backup = home / ".local/share/caparazon/backup"
    for name in MANIFESTS:
        damage(backup / name, how)
    before = snapshot(home)

    result = run(environ, *command)

    assert result.returncode == 1
    assert snapshot(home) == before
    assert "Traceback" not in result.stderr
    assert result.stderr.count("están dañados") == 1
    assert f"sh {backup}/recuperar.sh" in result.stderr


@pytest.mark.parametrize(
    "command",
    [("instalar",), ("desinstalar",), ("--simular",), ("desinstalar", "--simular")],
    ids="-".join,
)
def test_a_backup_without_manifests_is_never_reused(
    tmp_path: Path, environ: dict[str, str], command: tuple[str, ...]
) -> None:
    home = tmp_path / "home"
    install(environ, "instalar")
    backup = home / ".local/share/caparazon/backup"
    for name in MANIFESTS:
        (backup / name).unlink()
    before = snapshot(home)

    result = run(environ, *command)

    assert result.returncode == 1
    assert snapshot(home) == before
    assert f"sh {backup}/recuperar.sh" in result.stderr


def test_the_manual_recovery_saves_the_target_of_a_link(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    link, real = home / ".config/kglobalshortcutsrc", home / "dotfiles/atajos"
    real.parent.mkdir()
    link.rename(real)
    link.symlink_to(real)
    install(environ, "instalar")
    backup = home / ".local/share/caparazon/backup"
    script = ["sh", str(backup / "recuperar.sh")]

    for edited in ("editado uno", "editado dos"):
        real.write_text(edited, encoding="utf-8")
        subprocess.run(script, env=environ, check=True, capture_output=True)  # noqa: S603
        assert link.readlink() == real
        assert real.read_text(encoding="utf-8") == SHORTCUTS
        assert stat.S_IMODE(real.stat().st_mode) == 0o600

    saved = {
        path.read_text(encoding="utf-8")
        for path in backup.glob("apartado/*kglobalshortcutsrc*")
        if not path.is_symlink()
    }
    assert {"editado uno", "editado dos"} <= saved


@pytest.mark.parametrize("name", ["home", "it's home"])
def test_the_manual_recovery_restores_everything(
    tmp_path: Path, environ: dict[str, str], name: str
) -> None:
    """Se siguen a la letra los pasos que imprime el instalador."""
    home = (tmp_path / "home").rename(tmp_path / name)
    environ = environ | {"HOME": str(home)}
    shell = home / ".config/quickshell/caparazon"
    write(shell / "shell.qml", "// mia")
    write(shell / "it's mine.qml", "// mia")
    write(home / ".config/gtk-4.0/settings.ini", "[Settings]\ncuatro=4\n")
    write(home / "dotfiles/wm.service", "[Service]\n")
    unit = home / ".config/systemd/user/caparazon-shell.service"
    unit.symlink_to(home / "dotfiles/wm.service")
    before = snapshot(home)
    install(environ, "instalar", "--tema-apps")
    # Lo que haya ahora se aparta, nunca se pierde.
    write(home / ".local/bin/caparazon-wm", "editado")
    backup = home / ".local/share/caparazon/backup"
    for manifest in MANIFESTS:
        damage(backup / manifest, "truncado")

    steps = run(environ, "desinstalar").stderr
    index = (backup / "recuperar.sh").read_text(encoding="utf-8")
    for file in ("gtk-3.0/settings.ini", "gtk-4.0/settings.ini", "kglobalshortcutsrc"):
        assert f"{home}/.config/{file}" in index
    index_copy = tmp_path / "indice.sh"
    index_copy.write_text(index, encoding="utf-8")
    subprocess.run(["sh", "-n", str(index_copy)], check=True)  # noqa: S603, S607
    (tmp_path / "systemctl.log").unlink()
    commands = [
        line.partition("$ ")[2] for line in steps.splitlines() if "$ " in line
    ]
    assert len(commands) == 2
    for command in commands:
        subprocess.run(  # noqa: S603
            ["bash", "-c", command],  # noqa: S607
            env=environ,
            check=True,
            capture_output=True,
        )

    log = (tmp_path / "systemctl.log").read_text(encoding="utf-8")
    assert "disable --now caparazon-shell.service" in log
    assert "disable --now accent-theme.service" in log
    saved = home / ".local/share/caparazon/respaldo-danado"
    texts = [p.read_bytes() for p in saved.glob("apartado/*") if p.is_file()]
    assert b"editado" in texts
    shutil.rmtree(saved.parent)
    for trace in home.glob("integracion-*"):
        trace.unlink()
    assert snapshot(home) == before
    # Con el respaldo aparte, el instalador vuelve a funcionar.
    assert "no se quita nada" in install(environ, "desinstalar")


@pytest.mark.parametrize("cut", range(1, 5))
@pytest.mark.parametrize(
    "order", ["guardar", "despejar", "abrir-tanda", "sellar", "cerrar"]
)
def test_a_cut_between_the_two_manifests_is_safe(
    tmp_path: Path, environ: dict[str, str], order: str, cut: int
) -> None:
    """Los dos son válidos, pero uno va por detrás."""
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    backup = home / ".local/share/caparazon/backup"
    new = home / ".config/nuevo"
    write(new, "mio")
    code = """
import os, sys
sys.path.insert(0, sys.argv.pop(1))
cut = int(sys.argv.pop(1))
import respaldo
write, seen = respaldo.escribir, 0
def partial(path, *rest):
    global seen
    seen += path.name == "manifest.copia.json"
    if seen == cut and path.name == "manifest.copia.json":
        os._exit(9)
    write(path, *rest)
respaldo.escribir = partial
raise SystemExit(respaldo.main())
"""
    tool = REPOSITORY_ROOT / "integration/install"
    arguments = [str(tool), str(cut), "--carpeta", str(backup), order]
    if order == "cerrar":
        # Con algo que conservar, el respaldo no se borra al cerrarlo.
        write(home / ".config/kwinrc", "[NightColor]\n")
        shortcuts = str(home / ".config/kglobalshortcutsrc")
        steps = [["atajos.py", "restaurar", "--archivo", shortcuts], ["respaldo.py"]]
        for script, *rest in steps:
            last = ["restaurar"] if script == "respaldo.py" else []
            subprocess.run(  # noqa: S603
                [
                    sys.executable, "-B", str(tool / script), *rest,
                    "--carpeta", str(backup), *last,
                ],
                check=True,
                capture_output=True,
                env=environ,
            )
        write(home / ".local/bin/caparazon-wm", "posterior")
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-c", code, *arguments],
        input=f"propio\t{new}\n",
        capture_output=True,
        text=True,
        env=environ,
        check=False,
    )
    assert result.returncode in (0, 9), result.stderr

    install(environ, "desinstalar")

    assert new.read_text(encoding="utf-8") == "mio"
    new.unlink()
    (home / ".config/kwinrc").unlink(missing_ok=True)
    saved = home / ".local/share/caparazon"
    if order == "cerrar" and saved.exists():
        shutil.rmtree(saved)
    after = snapshot(home)
    if order == "cerrar" and cut > 1:
        # Cerrado del todo: lo que cambie después ya no es asunto nuestro.
        wm = home / ".local/bin/caparazon-wm"
        assert wm.read_text(encoding="utf-8") == "posterior"
        after[".local/bin/caparazon-wm"] = before[".local/bin/caparazon-wm"]
    assert after == before


# --- temporales y cortes de luz ----------------------------------------------


def test_foreign_neighbours_survive_after_a_cut(
    tmp_path: Path, environ: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar", "--tema-apps")
    foreign = [
        home / ".local/bin/caparazon-guardian.sh.tmp",
        home / ".local/bin/.caparazon-wm.notas.tmp",
        home / ".config/autostart/ezku-desktops-bridge.staging.desktop",
        home / ".config/gtk-3.0/colors.staging.css",
    ]
    for path in foreign:
        path.write_text("mio", encoding="utf-8")
    # Estos sí: llevan la marca que ponen la capa y el respaldo.
    own = [
        home / ".local/bin/.caparazon-wm.caparazon-nuevo",
        home / ".config/gtk-3.0/.colors.css.caparazon-motor-ab12_xyz.tmp",
        home / ".config/gtk-3.0/.colors.caparazon-staging.css",
    ]
    for path in own:
        path.write_text("a medias", encoding="utf-8")
    manifest = home / ".local/share/caparazon/backup/manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["estado"] = "incompleto"
    # Sin la suma que lleva, se usaría la copia.
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "integration/install"))
    data["suma"] = importlib.import_module("respaldo").suma(data)
    manifest.write_text(json.dumps(data), encoding="utf-8")

    install(environ, "desinstalar")

    assert all(path.read_text(encoding="utf-8") == "mio" for path in foreign)
    assert not any(path.exists() for path in own)
    for path in [*foreign, *home.glob("integracion-*")]:
        path.unlink()
    assert snapshot(home) == before


def test_the_layer_marks_the_temporary_files_of_the_engine(tmp_path: Path) -> None:
    code = """
import sys, tempfile, types
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from accent_caparazon import marcar_temporales
class Registro:
    output_path = Path("/x/colors.css")
    @property
    def staging_path(self):
        return Path("/x/colors.staging.css")
marcar_temporales(types.SimpleNamespace(TemplateRegistration=Registro))
print(Registro().staging_path)
print(tempfile.mkstemp(dir=sys.argv[2], prefix=".a.css.", suffix=".tmp")[1])
"""
    layer = REPOSITORY_ROOT / "integration/theme"
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-c", code, str(layer), str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    staging, temporary = result.stdout.split()
    assert staging == "/x/.colors.caparazon-staging.css"
    assert Path(temporary).name.startswith(".a.css.caparazon-motor-")


def test_the_backup_reaches_the_disk_before_the_originals_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "integration/install"))
    respaldo = importlib.import_module("respaldo")
    folder, original = tmp_path / "backup", tmp_path / "original"
    write(original / "dentro/uno", "1")
    write(tmp_path / "suelto", "2")
    synced: set[tuple[int, int]] = set()
    real_sync, real_delete = os.fsync, respaldo.borrar

    def sync(descriptor: int) -> None:
        info = os.fstat(descriptor)
        synced.add((info.st_ino, info.st_mtime_ns))
        real_sync(descriptor)

    def delete(path: Path) -> None:
        if path in (original, tmp_path / "suelto"):
            for saved in [folder, *folder.rglob("*")]:
                info = saved.stat()
                if saved.name != "cerrojo":
                    assert (info.st_ino, info.st_mtime_ns) in synced, saved
        real_delete(path)

    monkeypatch.setattr(os, "fsync", sync)
    monkeypatch.setattr(respaldo, "borrar", delete)
    with respaldo.Respaldo.abierto(folder) as backup:
        backup.guardar([("propio", original), ("propio", tmp_path / "suelto")])
    with respaldo.Respaldo.abierto(folder) as backup:
        backup.despejar()
    assert not original.exists()
    assert tmp_path.stat().st_ino in {inode for inode, _ in synced}


# --- FIFO, sockets y archivos vivos ------------------------------------------


def bounded(
    environ: dict[str, str], *command: str, seconds: float = 60, **options: object
) -> str:
    """Ejecuta con un límite que mata también a los hijos que se bloqueen."""
    process = subprocess.Popen(  # noqa: S603
        command,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        text=True,
        env=environ,
        start_new_session=True,
        **{"stdout": subprocess.PIPE} | options,
    )
    try:
        output, _ = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        output, _ = process.communicate()
        pytest.fail(f"se queda colgado: {command}\n{output}")
    assert process.returncode == 0, output
    return output or ""


def make_special(folder: Path) -> dict[str, int]:
    """Un FIFO y un socket; devuelve el inodo de cada uno."""
    folder.mkdir(parents=True, exist_ok=True)
    os.mkfifo(folder / "canal.fifo", 0o640)
    os.mknod(folder / "servicio.sock", stat.S_IFSOCK | 0o600)
    return {path.name: path.stat().st_ino for path in folder.iterdir()}


def fill_runtime(home: Path) -> None:
    """Lo que escriben la shell y sus ayudantes en una sesión de verdad."""
    cache, config = home / ".cache/caparazon", home / ".config/caparazon"
    os.mkfifo(cache / "cava.fifo", 0o600)  # modules/music/spectrumfeed.py
    os.mknod(cache / "record.sock", stat.S_IFSOCK | 0o600)  # caparazon-wm record
    for name in (
        "cava.conf", "waves.json", "waves.json.tmp", "record.json", "nightlight.json",
        "nightlight.json.4321.tmp", "clipboard-history.json", ".clipboard-x1y2.json",
        "calendar/trabajo.json", "calendar/trabajo.json.tmp", "lyrics/cancion.lrc",
        "weather.json", "update.log", "app-theme/matugen.toml",
    ):  # fmt: skip
        write(cache / name, "{}")
    write(cache / "cava-config/cava/shaders/pass_through.vert", "")
    (cache / "cava-config/pulse").symlink_to(home / ".config/pulse")
    # integration/bin/ezku-desktops-daemon.py
    write(home / ".cache/ezku-desktops.json", "{}")
    write(home / ".cache/ezku-desktops.json.tmp", "{")
    for name in (
        "style.json", "sound.json", "dock.json", "dock.json.tmp", "scale.env",
        "calendar.json", "weather.json", "record.json", "app-theme.json",
    ):  # fmt: skip
        write(config / name, "{}")
    write(home / ".config/caparazon-shell/meters.json", "{}")


@pytest.mark.parametrize("purge", [(), ("--purgar",)], ids=["normal", "purgar"])
def test_uninstall_after_real_use(
    tmp_path: Path, environ: dict[str, str], purge: tuple[str, ...]
) -> None:
    home = tmp_path / "home"
    write(home / ".config/pulse/cookie", "secreta")
    before = snapshot(home)
    install(environ, "instalar")
    fill_runtime(home)
    # Una actualización escribe encima: con un FIFO en medio se bloquearía.
    main = home / ".config/quickshell/caparazon/shell.qml"
    main.unlink()
    os.mkfifo(main)
    bounded(environ, str(INSTALLER), "instalar")
    assert main.is_file()

    output = bounded(environ, str(INSTALLER), "desinstalar", *purge)

    left = {name: node for name, node in snapshot(home).items() if name not in before}
    settings = (".config/caparazon", ".config/caparazon-shell")
    assert before.items() <= snapshot(home).items()
    if purge:
        assert left == {}
    else:
        assert left
        assert all(name.startswith(settings) for name in left), left
    # Lo que crea la shell en marcha no es una edición del usuario.
    assert "apartar" not in output


def test_the_uninstall_tells_what_it_is_doing(environ: dict[str, str]) -> None:
    install(environ, "instalar")
    output = bounded(environ, str(INSTALLER), "desinstalar")
    steps = [line for line in output.splitlines() if line.endswith("...")]
    assert "Ctrl+C" in output.partition(steps[0])[0]
    assert [step.split()[0] for step in steps] == [
        "Parando", "Devolviendo", "Devolviendo", "Avisando", "Limpiando",
    ]  # fmt: skip


def test_a_closed_terminal_does_not_cut_the_uninstall(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    before = snapshot(tmp_path / "home")
    install(environ, "instalar")
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "w") as nobody:
        bounded(environ, str(INSTALLER), "desinstalar", stdout=nobody)
    assert snapshot(tmp_path / "home") == before


@pytest.mark.parametrize(
    "folder", [".config/quickshell/caparazon", ".cache/caparazon"]
)
def test_special_files_of_the_user_come_back(
    tmp_path: Path, environ: dict[str, str], folder: str
) -> None:
    home = tmp_path / "home"
    inodes = make_special(home / folder)
    # También en el sitio exacto de un archivo que se sustituye.
    os.mkfifo(home / ".local/bin/caparazon-guardian.sh", 0o600)
    before = snapshot(home)

    for _ in range(2):
        bounded(environ, str(INSTALLER), "instalar", "--tema-apps")
    bounded(environ, str(INSTALLER), "desinstalar")

    for trace in home.glob("integracion-*"):
        trace.unlink()
    assert snapshot(home) == before
    # Es el mismo: un servidor que escuche en ese socket sigue accesible.
    assert {p.name: p.stat().st_ino for p in (home / folder).iterdir()} == inodes


@pytest.mark.parametrize("target", ["/dev/zero", "canal"])
def test_app_files_that_are_not_regular_are_never_read(
    tmp_path: Path, environ: dict[str, str], target: str
) -> None:
    home = tmp_path / "home"
    os.mkfifo(home / "canal")
    theme = home / ".config/kitty/theme.conf"
    theme.parent.mkdir()
    theme.symlink_to(home / target)
    os.mkfifo(home / ".config/kwinrc")
    before = snapshot(home)

    bounded(environ, str(INSTALLER), "instalar", "--tema-apps")
    bounded(environ, str(INSTALLER), "desinstalar")

    for trace in home.glob("integracion-*"):
        trace.unlink()
    assert snapshot(home) == before


def test_a_shortcuts_file_that_is_not_regular_is_left_alone(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    shortcuts = home / ".config/kglobalshortcutsrc"
    shortcuts.unlink()
    os.mkfifo(shortcuts)
    before = snapshot(home)

    output = bounded(environ, str(INSTALLER), "instalar")
    bounded(environ, str(INSTALLER), "desinstalar")

    assert "no es un archivo normal" in output
    assert snapshot(home) == before


def test_the_manual_recovery_handles_special_files(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    make_special(home / ".config/quickshell/caparazon")
    link, real = home / ".config/kglobalshortcutsrc", home / "atajos"
    link.rename(real)
    link.symlink_to(real)
    install(environ, "instalar")
    fill_runtime(home)
    # El destino de un enlace es ahora un FIFO: escribir en él bloquearía.
    real.unlink()
    os.mkfifo(real)
    script = home / ".local/share/caparazon/backup/recuperar.sh"

    bounded(environ, "sh", "-c", 'sh "$0" || test $? -eq 1', str(script))

    folder = snapshot(home / ".config/quickshell/caparazon")
    assert {name: node[0] for name, node in folder.items()} == {
        "canal.fifo": "especial",
        "servicio.sock": "especial",
    }
    assert real.is_fifo()
    assert (script.parent / "apartado").is_dir()


def test_files_that_vanish_while_working_are_tolerated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La shell sigue escribiendo con temporales mientras se copia y se borra."""
    monkeypatch.syspath_prepend(str(REPOSITORY_ROOT / "integration/install"))
    respaldo = importlib.import_module("respaldo")
    live, copy = tmp_path / "viva", tmp_path / "copia"
    live.mkdir()
    write(live / "fijo", "1")
    writer = subprocess.Popen(  # noqa: S603
        [  # noqa: S607
            "bash",
            "-c",
            'cd "$0"; while mkdir d; do : >d/a; mv d/a b; rm -r b d; done',
            str(live),
        ],
        stderr=subprocess.DEVNULL,
    )
    try:
        limit = time.monotonic() + 4
        while time.monotonic() < limit:
            assert "fijo" in respaldo.arbol(live)
            respaldo.copiar(live, copy)
            respaldo.sincronizar(live)
            assert (copy / "fijo").read_text(encoding="utf-8") == "1"
            respaldo.borrar(copy)
    finally:
        writer.kill()
        writer.wait()


def test_the_units_stop_within_a_limit(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    install(environ, "instalar")
    for unit in ("caparazon-shell", "accent-theme"):
        text = tmp_path / f"home/.config/systemd/user/{unit}.service"
        assert "\nTimeoutStopSec=10\n" in text.read_text(encoding="utf-8")


# --- fallos parciales --------------------------------------------------------


def test_shortcuts_with_invalid_utf8_survive_byte_by_byte(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    file = tmp_path / "home/.config/kglobalshortcutsrc"
    original = SHORTCUTS.encode() + b"[raro]\nnombre=\xff\xfe\n"
    file.write_bytes(original)
    before = snapshot(tmp_path / "home")
    install(environ, "instalar")
    assert b"_launch=Meta\n" in file.read_bytes()

    # KDE reescribe el archivo entre medias: no vale con devolver la copia.
    added = (b"[kwin]\n", b"[kwin]\notro=\xfd\n")
    file.write_bytes(file.read_bytes().replace(*added))
    install(environ, "desinstalar")
    assert file.read_bytes() == original.replace(*added)

    file.write_bytes(original)
    shutil.rmtree(tmp_path / "home/.local/share/caparazon")
    assert snapshot(tmp_path / "home") == before


def test_a_failing_step_does_not_stop_the_others(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    locked = home / ".local/share/applications"
    locked.chmod(0o500)
    try:
        result = run(environ, "desinstalar")
    finally:
        locked.chmod(0o755)

    assert result.returncode != 0
    assert "Ha fallado" in result.stderr
    assert "net.local.quickshell-2.desktop" in result.stdout
    assert (home / ".local/share/caparazon/backup/manifest.json").is_file()
    # Lo demás ya ha vuelto, y arreglada la causa basta con repetir.
    assert not (home / ".config/quickshell/caparazon").exists()
    assert "echo mio" in (home / ".local/bin/caparazon-wm").read_text(encoding="utf-8")
    install(environ, "desinstalar")
    assert snapshot(home) == before


def test_broken_shortcuts_do_not_stop_the_file_restore(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    install(environ, "instalar")
    file = home / ".config/kglobalshortcutsrc"
    saved = file.read_bytes()
    file.unlink()
    file.mkdir()

    result = run(environ, "desinstalar")

    assert result.returncode != 0
    assert "atajos" in result.stderr
    assert not (home / ".config/quickshell/caparazon").exists()
    assert (home / ".local/share/caparazon/backup/manifest.json").is_file()
    file.rmdir()
    file.write_bytes(saved)
    install(environ, "desinstalar")
    assert file.read_text(encoding="utf-8") == SHORTCUTS


def test_an_unreadable_original_leaves_no_trace(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    file = home / ".config/kwinrc"
    write(file, "[NightColor]\n")
    before = snapshot(home)
    file.chmod(0)

    result = run(environ, "instalar")

    file.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
    assert result.returncode != 0
    assert "No se ha cambiado nada" in result.stderr
    assert snapshot(home) == before


def test_edits_to_replaced_files_are_set_aside(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    home = tmp_path / "home"
    before = snapshot(home)
    install(environ, "instalar")
    wm = home / ".local/bin/caparazon-wm"
    wm.write_text("editado por mi\n", encoding="utf-8")
    write(home / ".config/quickshell/caparazon/extra.qml", "// añadido")

    output = install(environ, "desinstalar")

    saved = {
        path.read_text(encoding="utf-8")
        for path in home.glob(".local/share/caparazon/backup-*/editados/**/*")
        if path.is_file()
    }
    assert saved == {"editado por mi\n", "// añadido"}
    assert "lo cambiaste tú" in output
    after = snapshot(home)
    assert {name: after[name] for name in before} == before


# --- rutas con espacios ------------------------------------------------------


def test_paths_with_spaces_are_quoted(tmp_path: Path, environ: dict[str, str]) -> None:
    home = tmp_path / "mi casa"
    (tmp_path / "home").rename(home)
    spaced = environ | {"HOME": str(home)}
    before = snapshot(home)

    install(spaced, "instalar")

    units = home / ".config/systemd/user"
    shell = home / ".config/quickshell/caparazon"
    unit = (units / "caparazon-shell.service").read_text(encoding="utf-8")
    assert f'ExecStart="{shell}/scripts/caparazon-shell"\n' in unit
    assert f'Environment="PATH={home}/.local/bin:' in unit
    theme = (units / "accent-theme.service").read_text(encoding="utf-8")
    assert f'ExecStart="{home}/.local/bin/accent-theme" watch' in theme
    guardian = home / ".config/autostart/caparazon-guardian.desktop"
    text = guardian.read_text(encoding="utf-8")
    assert f'Exec="{home}/.local/bin/caparazon-guardian.sh"\n' in text
    menu = home / ".local/share/applications/net.local.quickshell-2.desktop"
    assert f'quickshell -p "{shell}" ipc' in menu.read_text(encoding="utf-8")
    found = subprocess.run(  # noqa: S603
        [str(home / ".local/bin/caparazon-shell-path")],
        capture_output=True,
        text=True,
        env=spaced,
        check=True,
    )
    assert found.stdout.strip() == str(shell)
    # Al actualizar reconoce la misma shell en vez de otra carpeta.
    assert "Reutilizando" not in install(spaced, "instalar")
    install(spaced, "desinstalar")
    assert snapshot(home) == before


# --- repositorio -------------------------------------------------------------


def test_a_branch_without_upstream_is_not_pulled(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    clone = tmp_path / "clon"
    ignored = shutil.ignore_patterns(".git", "__pycache__", "docs")
    shutil.copytree(REPOSITORY_ROOT, clone, ignore=ignored)
    run_git(clone, "init", "--quiet")

    result = run(environ, "instalar", installer=clone / "install.sh")

    assert result.returncode == 0, result.stderr
    assert "no sigue a ninguna remota" in result.stdout
