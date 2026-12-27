"""Contrato del lanzador de caparazon-wm: qué módulo carga y desde dónde."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "integration" / "bin"
LAUNCHER = BIN / "caparazon-wm.py"
FAKE_MODULE = "def main():\n    print({name!r})\n    return 3\n"


def run(command: Path, home: Path) -> subprocess.CompletedProcess[str]:
    environ = {**os.environ, "HOME": str(home)}
    # Los sandboxes de pruebas lo fijan; aquí se comprueba que sí se guarda.
    environ.pop("PYTHONDONTWRITEBYTECODE", None)
    return subprocess.run(  # noqa: S603
        [str(command), "detect"],
        capture_output=True,
        text=True,
        env=environ,
        timeout=30,
        check=False,
    )


def write_module(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    module = folder / "caparazon_wm.py"
    module.write_text(FAKE_MODULE.format(name=name), encoding="utf-8")
    return module


@pytest.fixture
def installed(tmp_path: Path) -> Path:
    """HOME con el comando instalado y un módulo que dice «instalado»."""
    command = tmp_path / "home/.local/bin/caparazon-wm"
    command.parent.mkdir(parents=True)
    shutil.copy(LAUNCHER, command)
    write_module(tmp_path / "home/.local/lib/caparazon-wm", "instalado")
    return command


@pytest.fixture
def cloned(tmp_path: Path) -> Path:
    """Repositorio con el lanzador y un módulo que dice «repo»."""
    folder = tmp_path / "repo/integration/bin"
    write_module(folder, "repo")
    return Path(shutil.copy(LAUNCHER, folder / "caparazon-wm.py"))


def test_the_installed_command_caches_the_bytecode(
    tmp_path: Path, installed: Path
) -> None:
    result = run(installed, tmp_path / "home")

    assert (result.returncode, result.stdout) == (3, "instalado\n"), result.stderr
    library = tmp_path / "home/.local/lib/caparazon-wm"
    assert list(library.glob("__pycache__/caparazon_wm.*.pyc"))


def test_the_repo_never_uses_the_installed_module(
    tmp_path: Path, installed: Path, cloned: Path
) -> None:
    home = tmp_path / "home"
    installed.unlink()
    installed.symlink_to(cloned)

    for command in (cloned, installed):
        assert run(command, home).stdout == "repo\n"

    (cloned.parent / "caparazon_wm.py").unlink()
    for command in (cloned, installed):
        result = run(command, home)
        assert result.returncode == 1
        assert result.stdout == ""


def test_links_to_the_command_and_to_its_folder_work(
    tmp_path: Path, installed: Path
) -> None:
    home = tmp_path / "home"
    link = tmp_path / "enlace"
    link.symlink_to(installed)
    assert run(link, home).stdout == "instalado\n"

    # ~/.local/bin enlazada a una carpeta de dotfiles.
    dotfiles = tmp_path / "dotfiles"
    installed.parent.rename(dotfiles)
    installed.parent.symlink_to(dotfiles)
    assert run(installed, home).stdout == "instalado\n"


def test_a_read_only_folder_works_without_cache(
    tmp_path: Path, installed: Path
) -> None:
    library = tmp_path / "home/.local/lib/caparazon-wm"
    library.chmod(0o555)
    try:
        result = run(installed, tmp_path / "home")
    finally:
        library.chmod(0o755)

    assert (result.returncode, result.stdout) == (3, "instalado\n"), result.stderr
    assert result.stderr == ""


def test_a_missing_module_is_explained(tmp_path: Path, installed: Path) -> None:
    shutil.rmtree(tmp_path / "home/.local/lib/caparazon-wm")

    result = run(installed, tmp_path / "home")

    assert result.returncode == 1
    assert "falta caparazon_wm.py" in result.stderr
    assert "install.sh" in result.stderr
    assert "Traceback" not in result.stderr
