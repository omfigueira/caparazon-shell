"""Contrato de la integración de Caparazón con el motor accent-theme."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Mapping

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
THEME_DIR = REPOSITORY_ROOT / "integration" / "theme"
TEMPLATE_FILE = THEME_DIR / "quickshell-matugen.json"
DESCRIPTOR_FILE = THEME_DIR / "accent-theme.toml"
TOKENS_FILE = THEME_DIR / "required-tokens.txt"
INSTALLER = REPOSITORY_ROOT / "install.sh"
PALETTE_QML = REPOSITORY_ROOT / "theme" / "MatugenPalette.qml"
ENGINE_REPOSITORY = "https://github.com/ezku100/accent-theme.git"
ADAPTER_PROPERTY_PATTERN = re.compile(r"^\s+property string (\w+):", re.MULTILINE)

# Motor mínimo con la misma forma que el real en lo que usa la capa de
# Caparazón: los nombres que anula, el registro y la CLI. Las integraciones de
# apps dejan un archivo a la vista para poder comprobar que no se ejecutan.
FAKE_ENGINE_MODULES = {
    "__init__.py": "",
    "paths.py": """
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ThemePaths:
    home: Path
    config_home: Path

    @property
    def templates_d_dir(self):
        return self.config_home / "templates.d"

    @classmethod
    def from_environment(cls, environ):
        home = Path(environ["HOME"])
        config = Path(environ.get("XDG_CONFIG_HOME", home / ".config"))
        return cls(home, config / "accent-theme")
""",
    "registry.py": """
import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace


@dataclass(frozen=True)
class TemplateRegistration:
    name: str
    input_path: Path
    output_path: Path


def parse_descriptor(path):
    return SimpleNamespace(**tomllib.loads(path.read_text(encoding="utf-8")))


def expand_home_path(raw_path, home):
    return Path(os.path.expanduser(raw_path)).resolve()


def _is_within(path, parent):
    return path.is_relative_to(parent)


def load_registrations(paths):
    found = []
    for descriptor in sorted((paths.config_home / "templates.d").glob("*.toml")):
        values = parse_descriptor(descriptor)
        output = expand_home_path(values.output_path, paths.home)
        if not _is_within(output, paths.home):
            raise RuntimeError(f"{descriptor}: {output} fuera de HOME")
        found.append(
            TemplateRegistration(values.name, Path(values.input_path), output)
        )
    return tuple(found)


def rebuild_config(paths):
    registrations = load_registrations(paths)
    names = [registration.name for registration in registrations]
    (paths.config_home / "matugen.toml").write_text(json.dumps(names))
    return registrations
""",
    "generation.py": """
import json

from accent_theme.registry import rebuild_config


def _intrude(paths, name):
    (paths.home / name).write_text("intruso")


def apply_app_integrations(paths):
    _intrude(paths, "integracion-apps")


def apply_live_integrations(paths):
    _intrude(paths, "integracion-viva")


def _sync_kde(paths):
    _intrude(paths, "integracion-kde")


def _sync_niri(paths):
    _intrude(paths, "integracion-niri")


def _publish(registration):
    output = registration.output_path
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        payload = json.loads(registration.input_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        output.write_text("generado", encoding="utf-8")
        return
    rendered = {key: "#112233" for key in payload}
    output.write_text(json.dumps(rendered, indent=2), encoding="utf-8")


def generate_once(paths):
    for registration in rebuild_config(paths):
        _publish(registration)
    _sync_kde(paths)
    _sync_niri(paths)
    apply_app_integrations(paths)
    apply_live_integrations(paths)
""",
    "cli.py": """
import json
import os
import shutil
import tomllib
from pathlib import Path

from accent_theme.generation import generate_once
from accent_theme.paths import ThemePaths
from accent_theme.registry import expand_home_path, rebuild_config

DEFAULT_GENERATE_COMMAND = ("accent-theme", "generate")


def _handle_generate(paths):
    generate_once(paths)


def _handle_watch():
    print(json.dumps(DEFAULT_GENERATE_COMMAND))


def _register(paths, app, descriptor):
    values = tomllib.loads(descriptor.read_text(encoding="utf-8"))
    template_name = Path(values["input_path"]).name
    installed = paths.config_home / "templates" / app / template_name
    installed.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(descriptor.parent / template_name, installed)
    descriptors = paths.config_home / "templates.d"
    descriptors.mkdir(parents=True, exist_ok=True)
    values["input_path"] = str(installed)
    # Como el real: guarda la ruta ya expandida y valida todos los registros.
    values["output_path"] = str(expand_home_path(values["output_path"], paths.home))
    lines = [f"{key} = {json.dumps(value)}" for key, value in values.items()]
    (descriptors / f"{app}.toml").write_text(chr(10).join(lines))
    rebuild_config(paths)


def main(argv):
    paths = ThemePaths.from_environment(os.environ)
    if argv[0] == "register":
        _register(paths, argv[2], Path(argv[4]))
    elif argv[0] == "generate":
        _handle_generate(paths)
    elif argv[0] == "watch":
        _handle_watch()
    return 0
""",
}


def run_git(repository: Path, *arguments: str) -> None:
    """Ejecuta git en el repositorio indicado."""
    git = shutil.which("git") or "git"
    _ = subprocess.run(  # noqa: S603
        [git, "-C", str(repository), *arguments],
        check=True,
    )


def make_fake_engine(tmp_path: Path) -> Path:
    """Crea un repositorio Git local que imita al motor accent-theme."""
    source = tmp_path / "engine"
    source.mkdir()
    package = source / "src" / "accent_theme"
    package.mkdir(parents=True)
    for name, contents in FAKE_ENGINE_MODULES.items():
        _ = (package / name).write_text(contents, encoding="utf-8")
    # Una app ajena, para comprobar que sólo entra con --tema-apps.
    (source / "templates" / "gtk3").mkdir(parents=True)
    _ = (source / "templates" / "gtk3" / "gtk3.css").write_text(
        "/* plantilla */", encoding="utf-8"
    )
    (source / "templates.d").mkdir()
    _ = (source / "templates.d" / "gtk3.toml").write_text(
        'name = "gtk3-matugen"\n'
        'input_path = "~/gtk3.css"\n'
        'output_path = "~/.config/gtk-3.0/colors.css"\n',
        encoding="utf-8",
    )
    git = shutil.which("git") or "git"
    _ = subprocess.run([git, "init", "--quiet", str(source)], check=True)  # noqa: S603
    run_git(source, "add", "-A")
    run_git(
        source,
        "-c",
        "user.email=contrato@accent-theme.test",
        "-c",
        "user.name=Contrato",
        "commit",
        "--quiet",
        "-m",
        "motor falso",
    )
    return source


def make_fake_matugen(tmp_path: Path, version: str = "4.2.0") -> Path:
    """Un matugen que sólo sabe decir su versión."""
    binary = tmp_path / f"matugen-{version}"
    _ = binary.write_text(f"#!/bin/sh\necho matugen {version}\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    return binary


def isolated_environment(
    tmp_path: Path,
    *,
    engine_repository: Path,
) -> dict[str, str]:
    """Prepara un HOME aislado con el motor local como repositorio remoto."""
    home = tmp_path / "home"
    home.mkdir()
    return {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "ACCENT_THEME_REPO": str(engine_repository),
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus",
        # El contrato no depende de las versiones que tenga la máquina.
        "CAPARAZON_SKIP_VERSION_CHECK": "1",
        "MATUGEN": str(make_fake_matugen(tmp_path)),
        # Este contrato es de Plasma: sin esto el instalador deduce el
        # compositor de los procesos vivos y la prueba dependería de en qué
        # sesión esté la máquina.
        "CAPARAZON_COMPOSITOR": "kde",
    }


def run_installer(
    action: str,
    environ: Mapping[str, str],
) -> subprocess.CompletedProcess[str]:
    """Ejecuta el instalador de Caparazón con la acción indicada."""
    return subprocess.run(  # noqa: S603
        [str(INSTALLER), action],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=dict(environ),
    )


@pytest.mark.needs_sandbox
def test_installer_does_not_duplicate_an_existing_shell(tmp_path: Path) -> None:
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)
    home = tmp_path / "home"
    existing = home / "Projects" / "caparazon-shell"
    (existing / "scripts").mkdir(parents=True)
    _ = (existing / "shell.qml").write_text(
        "// shell del clon\n",
        encoding="utf-8",
    )
    launcher = existing / "scripts" / "caparazon-shell"
    _ = launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    unit_dir = home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True)
    _ = (unit_dir / "caparazon-shell.service").write_text(
        f"[Service]\nExecStart={launcher}\n",
        encoding="utf-8",
    )

    result = run_installer("instalar", environ)

    assert result.returncode == 0, result.stderr
    assert (
        existing / "shell.qml"
    ).read_text(encoding="utf-8") == "// shell del clon\n"
    assert not (home / ".config" / "quickshell" / "caparazon").exists()
    unit = (
        home / ".config" / "systemd" / "user" / "caparazon-shell.service"
    ).read_text(encoding="utf-8")
    assert str(existing) in unit


@pytest.mark.needs_sandbox
def test_installer_removes_stale_autostart_entries(tmp_path: Path) -> None:
    """Un resto del ``.desktop`` en autostart abre una segunda shell."""
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)
    home = tmp_path / "home"
    autostart = home / ".config" / "autostart"
    autostart.mkdir(parents=True)
    stale = autostart / "caparazon.desktop.bak.20260101-000000"
    _ = stale.write_text("[Desktop Entry]\n", encoding="utf-8")

    result = run_installer("instalar", environ)

    assert result.returncode == 0, result.stderr
    assert not stale.exists()


@pytest.mark.needs_sandbox
def test_installer_registers_the_global_menu_shortcut(tmp_path: Path) -> None:
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)

    result = run_installer("instalar", environ)

    assert result.returncode == 0, result.stderr
    home = tmp_path / "home"
    desktop = (
        home / ".local" / "share" / "applications" / "net.local.quickshell-2.desktop"
    )
    assert desktop.is_file()
    content = desktop.read_text(encoding="utf-8")
    assert "ipc call menu toggle" in content
    assert str(home / ".config" / "quickshell" / "caparazon") in content
    shortcuts = (home / ".config" / "kglobalshortcutsrc").read_text(encoding="utf-8")
    assert "[services][net.local.quickshell-2.desktop]" in shortcuts
    assert "_launch=Meta" in shortcuts


@pytest.mark.needs_sandbox
def test_installer_frees_meta_from_the_plasma_launcher(tmp_path: Path) -> None:
    """Meta no puede estar en dos acciones: KGlobalAccel no dispara ninguna."""
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)
    home = tmp_path / "home"
    config = home / ".config"
    config.mkdir(parents=True)
    shortcuts = config / "kglobalshortcutsrc"
    shortcuts.write_text(
        "[plasmashell]\n"
        "activate application launcher=Meta\\tAlt+F1,Meta\\tAlt+F1,Lanzador\n"
        "other action=Ctrl+Space,Ctrl+Space,Otra\n",
        encoding="utf-8",
    )

    result = run_installer("instalar", environ)

    assert result.returncode == 0, result.stderr
    content = shortcuts.read_text(encoding="utf-8")
    assert "activate application launcher=Alt+F1," in content
    assert "_launch=Meta" in content
    # El resto de atajos de plasmashell no se toca.
    assert "other action=Ctrl+Space,Ctrl+Space,Otra" in content


@pytest.mark.needs_sandbox
def test_installer_keeps_a_custom_plasma_launcher_shortcut(tmp_path: Path) -> None:
    """Si el lanzador ya no usa Meta, no se le cambia el atajo."""
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)
    home = tmp_path / "home"
    config = home / ".config"
    config.mkdir(parents=True)
    shortcuts = config / "kglobalshortcutsrc"
    shortcuts.write_text(
        "[plasmashell]\n"
        "activate application launcher=Ctrl+Space,Ctrl+Space,Lanzador\n",
        encoding="utf-8",
    )

    result = run_installer("instalar", environ)

    assert result.returncode == 0, result.stderr
    content = shortcuts.read_text(encoding="utf-8")
    assert "activate application launcher=Ctrl+Space,Ctrl+Space,Lanzador" in content
    assert "_launch=Meta" in content


def test_template_publishes_every_required_token() -> None:
    template = cast(
        "dict[str, str]",
        json.loads(TEMPLATE_FILE.read_text(encoding="utf-8")),
    )
    tokens = TOKENS_FILE.read_text(encoding="utf-8").split()

    assert set(template) == set(tokens)
    for value in template.values():
        assert value.startswith("{{colors.")
        assert value.endswith(".dark.hex}}")


def test_descriptor_registers_the_caparazon_palette() -> None:
    values = cast(
        "dict[str, str]",
        tomllib.loads(DESCRIPTOR_FILE.read_text(encoding="utf-8")),
    )

    assert values["name"] == "caparazon-shell-matugen"
    assert values["input_path"].endswith(
        "templates/caparazon-shell/quickshell-matugen.json",
    )
    assert values["output_path"] == "~/.cache/caparazon/colors.json"


def load_descriptor(filename: str) -> dict[str, object]:
    """Carga un descriptor del tema como diccionario sin tipar sus valores."""
    return cast(
        "dict[str, object]",
        tomllib.loads((THEME_DIR / filename).read_text(encoding="utf-8")),
    )


def test_the_templates_share_the_same_tokens() -> None:
    tokens = set(TOKENS_FILE.read_text(encoding="utf-8").split())

    for name in (
        "quickshell-matugen.json",
        "quickshell-oled.json",
        "quickshell-perla.json",
        "quickshell-ghost.json",
        "quickshell-mamba-negra.json",
        "quickshell-liquid-glass.json",
    ):
        template = cast(
            "dict[str, str]",
            json.loads((THEME_DIR / name).read_text(encoding="utf-8")),
        )
        assert set(template) == tokens, name


def test_the_descriptors_cover_the_six_styles() -> None:
    material = load_descriptor("accent-theme.toml")
    oled = load_descriptor("accent-theme-oled.toml")
    perla = load_descriptor("accent-theme-perla.toml")
    ghost = load_descriptor("accent-theme-ghost.toml")
    mamba = load_descriptor("accent-theme-mamba-negra.toml")
    glass = load_descriptor("accent-theme-liquid-glass.toml")

    assert material["name"] == "caparazon-shell-matugen"
    assert oled["name"] == "caparazon-shell-oled"
    assert perla["name"] == "caparazon-shell-perla"
    assert ghost["name"] == "caparazon-shell-ghost"
    assert mamba["name"] == "caparazon-shell-mamba-negra"
    assert glass["name"] == "caparazon-shell-liquid-glass"
    assert oled["saturation"] == 1.45
    assert ghost["saturation"] == 1.45
    assert "saturation" not in material
    assert "saturation" not in perla
    # Mamba Negra no sube la saturación: usa la intensidad de acento de Perla.
    assert "saturation" not in mamba
    assert oled["output_path"] == "~/.cache/caparazon/colors-oled.json"
    assert perla["output_path"] == "~/.cache/caparazon/colors-perla.json"
    assert ghost["output_path"] == "~/.cache/caparazon/colors-ghost.json"
    assert mamba["output_path"] == "~/.cache/caparazon/colors-mamba-negra.json"
    assert glass["output_path"] == "~/.cache/caparazon/colors-liquid-glass.json"


def test_the_oled_and_perla_templates_use_their_own_backgrounds() -> None:
    oled = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-oled.json").read_text(encoding="utf-8")),
    )
    perla = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-perla.json").read_text(encoding="utf-8")),
    )

    assert oled["surface"] == "#000000"
    assert oled["primary"] == "{{colors.primary.dark.hex}}"
    assert perla["surface"] == "#FAF9F6"
    accent_keys = (
        "primary",
        "fgPrimary",
        "secondary",
        "tertiary",
        "error",
        "errorContainer",
        "fgErrorContainer",
    )
    assert all(perla[key].endswith(".light.hex}}") for key in accent_keys)


def test_ghost_keeps_a_white_base_but_the_capsule_stands_out() -> None:
    """Ghost: la base es blanco puro, la cápsula un blanco apenas distinto."""
    perla = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-perla.json").read_text(encoding="utf-8")),
    )
    ghost = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-ghost.json").read_text(encoding="utf-8")),
    )

    # La base sí es blanco puro.
    assert ghost["surface"] == "#FFFFFF"
    assert ghost["surfaceContainerLowest"] == "#FFFFFF"
    assert perla["surface"] == "#FAF9F6"

    # La cápsula (surfaceContainer) no puede ser blanco: se perdería.
    assert ghost["surfaceContainer"] != "#FFFFFF"
    assert ghost["surfaceContainer"] != ghost["surface"]

    # Los contenedores bajan de tono para que chips y hover se distingan.
    scale = (
        "surfaceContainerLowest",
        "surfaceContainerLow",
        "surfaceContainer",
        "surfaceContainerHigh",
        "surfaceContainerHighest",
    )
    values = [ghost[key] for key in scale]
    assert values == sorted(values, reverse=True), values

    # El texto y los contornos son los de Perla; los acentos, los de OLED.
    for key in ("fgSurface", "fgSurfaceVariant", "outline", "outlineVariant"):
        assert ghost[key] == perla[key]
    oled = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-oled.json").read_text(encoding="utf-8")),
    )
    for key in (
        "primary",
        "fgPrimary",
        "secondary",
        "tertiary",
        "error",
        "errorContainer",
        "fgErrorContainer",
    ):
        assert ghost[key] == oled[key]
    assert ghost["primary"] == "{{colors.primary.dark.hex}}"


def test_mamba_negra_is_oled_with_perla_accent_intensity() -> None:
    """Mamba Negra: OLED con el fondo en negro puro y el acento de Perla."""
    oled = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-oled.json").read_text(encoding="utf-8")),
    )
    perla = cast(
        "dict[str, str]",
        json.loads((THEME_DIR / "quickshell-perla.json").read_text(encoding="utf-8")),
    )
    mamba = cast(
        "dict[str, str]",
        json.loads(
            (THEME_DIR / "quickshell-mamba-negra.json").read_text(encoding="utf-8")
        ),
    )

    surfaces = (
        "surfaceContainerHigh",
        "surfaceContainerHighest",
        "fgSurface",
        "fgSurfaceVariant",
        "outline",
        "outlineVariant",
    )
    assert all(mamba[key] == oled[key] for key in surfaces)
    # Negro puro también en las superficies que OLED aclara: píxeles apagados.
    black = (
        "surface",
        "surfaceContainerLowest",
        "surfaceContainerLow",
        "surfaceContainer",
    )
    assert all(mamba[key] == "#000000" for key in black)
    accent_keys = (
        "primary",
        "fgPrimary",
        "secondary",
        "tertiary",
        "error",
        "errorContainer",
        "fgErrorContainer",
    )
    # El acento es el de Perla (tono saturado), no el `.dark` de OLED.
    assert all(mamba[key] == perla[key] for key in accent_keys)
    assert mamba["primary"] == "{{colors.primary.light.hex}}"


def test_liquid_glass_follows_the_wallpaper_palette() -> None:
    """Todas las muestras del cristal salen de los roles dinámicos de matugen."""
    glass = cast(
        "dict[str, str]",
        json.loads(
            (THEME_DIR / "quickshell-liquid-glass.json").read_text(encoding="utf-8")
        ),
    )
    tokens = set(TOKENS_FILE.read_text(encoding="utf-8").split())

    assert set(glass) == tokens
    assert all(value.startswith("{{colors.") and value.endswith(".dark.hex}}")
               for value in glass.values())
    assert glass["primary"] == "{{colors.primary.dark.hex}}"
    assert glass["secondary"] == "{{colors.secondary.dark.hex}}"
    assert glass["tertiary"] == "{{colors.tertiary.dark.hex}}"


def test_qml_reads_exactly_the_contract_tokens() -> None:
    contents = PALETTE_QML.read_text(encoding="utf-8")
    adapter = set(ADAPTER_PROPERTY_PATTERN.findall(contents))
    tokens = set(TOKENS_FILE.read_text(encoding="utf-8").split())

    assert adapter == tokens


def test_installer_bootstraps_the_engine_repository() -> None:
    contents = INSTALLER.read_text(encoding="utf-8")

    assert ENGINE_REPOSITORY in contents
    assert "accent-theme/source" in contents
    assert "--app caparazon-shell" in contents


def test_installer_requires_the_theme_dependencies() -> None:
    contents = INSTALLER.read_text(encoding="utf-8")

    for dependency in ("matugen", "inotifywait", "flock", "kreadconfig6"):
        assert dependency in contents
    assert "apt install" in contents


def test_installer_validates_the_generated_palette() -> None:
    contents = INSTALLER.read_text(encoding="utf-8")

    assert "required-tokens.txt" in contents
    assert "caparazon/colors.json" in contents


def test_installer_registers_and_validates_every_palette() -> None:
    contents = INSTALLER.read_text(encoding="utf-8")

    for descriptor in (
        "accent-theme-oled.toml",
        "accent-theme-perla.toml",
        "accent-theme-ghost.toml",
        "accent-theme-mamba-negra.toml",
        "accent-theme-liquid-glass.toml",
    ):
        assert descriptor in contents
    for palette in (
        "colors-oled.json",
        "colors-perla.json",
        "colors-ghost.json",
        "colors-mamba-negra.json",
        "colors-liquid-glass.json",
    ):
        assert palette in contents
    # Cada descriptor del repo se registra, se valida y se apunta para quitarlo.
    styles = sorted(
        path.stem.removeprefix("accent-theme-")
        for path in (REPOSITORY_ROOT / "integration" / "theme").glob(
            "accent-theme-*.toml"
        )
    )
    assert len(styles) == 22
    for style in styles:
        name = style.upper().replace("-", "_")
        assert (
            f"register --app caparazon-shell-{style} \\\n"
            f'        --descriptor "$ACCENT_THEME_DESCRIPTOR_{name}"\n'
        ) in contents, style
        assert f"caparazon/colors-{style}.json" in contents, style
        for kind in ("INSTALLED_DESCRIPTOR", "TEMPLATE_DIR"):
            assert f'        "$ACCENT_THEME_{kind}_{name}"' in contents, style
    assert contents.count("register --app caparazon-shell") == 23


def test_palette_read_errors_are_visible() -> None:
    contents = PALETTE_QML.read_text(encoding="utf-8")

    assert "printErrors: true" in contents
    assert 'property string surface: "#141218"' in contents


@pytest.mark.needs_sandbox
def test_isolated_install_registers_the_palette(tmp_path: Path) -> None:
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)

    result = run_installer("instalar", environ)

    home = tmp_path / "home"
    assert result.returncode == 0, result.stderr
    palette = home / ".cache" / "caparazon" / "colors.json"
    assert palette.is_file()
    payload = cast(
        "dict[str, str]",
        json.loads(palette.read_text(encoding="utf-8")),
    )
    tokens = TOKENS_FILE.read_text(encoding="utf-8").split()
    assert set(payload) == set(tokens)
    assert (
        home / ".config" / "accent-theme" / "templates.d" / "caparazon-shell.toml"
    ).is_file()
    for app in ("oled", "perla", "ghost", "mamba-negra", "liquid-glass"):
        assert (
            home
            / ".config"
            / "accent-theme"
            / "templates.d"
            / f"caparazon-shell-{app}.toml"
        ).is_file()
        palette = home / ".cache" / "caparazon" / f"colors-{app}.json"
        assert palette.is_file(), palette
        generated = cast(
            "dict[str, str]",
            json.loads(palette.read_text(encoding="utf-8")),
        )
        assert set(generated) == set(tokens)
    assert (
        home / ".local" / "share" / "accent-theme" / "source" / "src"
    ).is_dir()


@pytest.mark.needs_sandbox
def test_isolated_uninstall_removes_the_registration(tmp_path: Path) -> None:
    if shutil.which("git") is None:
        pytest.skip("git no disponible")
    engine = make_fake_engine(tmp_path)
    environ = isolated_environment(tmp_path, engine_repository=engine)
    _ = run_installer("instalar", environ)

    result = run_installer("desinstalar", environ)

    home = tmp_path / "home"
    assert result.returncode == 0, result.stderr
    assert not (
        home / ".config" / "accent-theme" / "templates.d" / "caparazon-shell.toml"
    ).exists()
    assert not (home / ".cache" / "caparazon" / "colors.json").exists()
    for app in ("oled", "perla", "ghost", "mamba-negra", "liquid-glass"):
        assert not (
            home
            / ".config"
            / "accent-theme"
            / "templates.d"
            / f"caparazon-shell-{app}.toml"
        ).exists()
        assert not (home / ".cache" / "caparazon" / f"colors-{app}.json").exists()
    assert not (home / ".local" / "bin" / "accent-theme").exists()
    assert not (home / ".local" / "share" / "accent-theme").exists()
