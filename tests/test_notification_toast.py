"""Tarjeta flotante de avisos: contrato con la shell y con el chip."""

from __future__ import annotations

from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
TOAST = REPOSITORY_ROOT / "modules" / "notifications" / "NotificationToast.qml"
SHELL = REPOSITORY_ROOT / "shell.qml"


def test_the_shell_wires_the_toast_to_the_server_and_dnd() -> None:
    contents = SHELL.read_text(encoding="utf-8")

    assert 'import "modules/notifications"' in contents
    block = contents.split("NotificationToast {", 1)[1].split("}", 1)[0]
    assert "server: notifServer" in block
    assert "suppressed: shellRoot.quickState.doNotDisturb" in block


def test_the_toast_never_takes_focus_nor_space() -> None:
    contents = TOAST.read_text(encoding="utf-8")

    assert "focusable: false" in contents
    assert "exclusiveZone: 0" in contents
    assert "mask: Region { item: card }" in contents


def test_external_text_is_always_plain() -> None:
    """Un aviso no puede meter HTML ni cargar imágenes remotas."""
    contents = TOAST.read_text(encoding="utf-8")

    for source in ("root.appName ||", "root.summary ||", "root.body\n"):
        block = contents.split(f"text: {source}", 1)[1].split("}", 1)[0]
        assert "textFormat: Text.PlainText" in block


def test_hovering_keeps_the_toast_after_the_chip_expires_it() -> None:
    contents = TOAST.read_text(encoding="utf-8")

    assert "else if (!cardHover.hovered)" in contents
    assert "if (!hovered && !root.notification)" in contents


def test_every_notification_view_uses_the_installed_app_icon() -> None:
    """Chip, tarjeta e historial enseñan el mismo icono que el resto del sistema."""
    for view in (
        TOAST,
        REPOSITORY_ROOT / "modules" / "bar" / "NotificationChip.qml",
        REPOSITORY_ROOT / "modules" / "secondmenu" / "NotificationHistory.qml",
    ):
        assert "IconResolver.notificationIcon(" in view.read_text(encoding="utf-8")


def test_bar_app_icons_follow_the_bar_tint_setting() -> None:
    for name in ("ActiveWindow.qml", "TrayItem.qml"):
        contents = (REPOSITORY_ROOT / "modules" / "bar" / name).read_text(
            encoding="utf-8"
        )
        assert "colorization: ShellLayout.barIconTint ? 1.0 : 0.0" in contents


def test_the_bar_reserves_nothing_until_its_settings_are_loaded() -> None:
    """Si no, una barra dinámica deja su franja reservada tras cada arranque."""
    contents = (REPOSITORY_ROOT / "modules" / "bar" / "Bar.qml").read_text(
        encoding="utf-8"
    )
    assert "exclusiveZone: bar.shown && ShellLayout.loaded\n" in contents
