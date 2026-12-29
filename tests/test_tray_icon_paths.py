"""Iconos de bandeja que llegan como ruta absoluta."""

from __future__ import annotations

from pathlib import Path

TRAY_ITEM = Path(__file__).resolve().parents[1] / "modules" / "bar" / "TrayItem.qml"


def test_an_existing_path_wins_over_the_theme_name() -> None:
    """Proton VPN publica un SVG propio que no está en ningún tema."""
    body = TRAY_ITEM.read_text(encoding="utf-8").split("function normalizeIcon", 1)[1]

    direct = body.index("Quickshell.iconPath(decoded, true)")
    assert direct < body.index('decoded.split("/").pop()')
