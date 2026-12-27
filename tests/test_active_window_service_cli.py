"""Contrato: ActiveWindowService habla con caparazon-wm (windows y watch)."""

import re
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SERVICE = REPOSITORY_ROOT / "modules" / "bar" / "ActiveWindowService.qml"
MODULE = REPOSITORY_ROOT / "integration" / "bin" / "caparazon_wm.py"


def test_active_window_service_uses_cli() -> None:
    contents = SERVICE.read_text(encoding="utf-8")
    assert '"caparazon-wm"' in contents
    assert '"windows"' in contents


def test_one_watcher_feeds_both_services() -> None:
    """Un solo proceso permanente: los servicios sólo hacen su lectura inicial."""
    bar = REPOSITORY_ROOT / "modules" / "bar"
    watcher = (bar / "CompositorWatcher.qml").read_text(encoding="utf-8")
    assert 'command: ["caparazon-wm", "watch"]' in watcher
    assert "windowsService.applyState(message.state)" in watcher
    assert "workspacesService.applyState(message.state)" in watcher

    shell = (REPOSITORY_ROOT / "shell.qml").read_text(encoding="utf-8")
    assert shell.count("CompositorWatcher {") == 1
    assert "windowsService: activeWindowService" in shell
    assert "workspacesService: workspacesSvc" in shell

    for qml in (REPOSITORY_ROOT / "modules").rglob("*.qml"):
        contents = qml.read_text(encoding="utf-8")
        assert '"watch-windows"' not in contents, qml
        assert '"watch-workspaces"' not in contents, qml


def test_the_watcher_is_relaunched_after_a_wait() -> None:
    """Su caída deja sin datos al dock y al pager: se relanza, pero sin prisa."""
    watcher = (
        REPOSITORY_ROOT / "modules" / "bar" / "CompositorWatcher.qml"
    ).read_text(encoding="utf-8")
    assert "onRunningChanged:" in watcher
    assert "restartTimer.restart()" in watcher
    interval = re.search(r"interval: (\d+)", watcher)
    assert interval is not None
    assert int(interval.group(1)) >= 1000


def test_active_window_service_has_no_kwin_journal() -> None:
    contents = SERVICE.read_text(encoding="utf-8")
    assert "journalctl" not in contents
    assert "KWinActiveTitle" not in contents
    assert "_COMM=kwin_wayland" not in contents


def test_active_window_service_keeps_public_api() -> None:
    contents = SERVICE.read_text(encoding="utf-8")
    assert "property string appId" in contents
    assert "property string title" in contents
    assert "property var windowAppIds" in contents


def test_cli_has_windows_subcommands() -> None:
    contents = MODULE.read_text(encoding="utf-8")
    assert 'cmd == "windows"' in contents
    assert 'cmd == "watch-windows"' in contents
    assert 'cmd == "watch"' in contents
    assert "def windows_state" in contents
