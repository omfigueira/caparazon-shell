"""La barra horizontal centra sus módulos en la franja visible.

El `frame` mide `barHeight + shadowPad`, así que su centro vertical queda
6 px del lado interior: los módulos parecían pegados al borde en vez de
centrados. El ancla buena es el centro de la franja visible, y en el eje
vertical de la columna el centro del frame sí coincide con el de la barra.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BAR = REPOSITORY_ROOT / "modules" / "bar" / "Bar.qml"
LAUNCHER_BUTTON = REPOSITORY_ROOT / "modules" / "bar" / "LauncherButton.qml"


def background_card(module: str) -> str:
    """Cuerpo de la GlassCard que hace de fondo de un botón de la barra."""
    path = REPOSITORY_ROOT / "modules" / "bar" / module
    contents = path.read_text(encoding="utf-8")
    start = contents.index("\n    GlassCard {")
    return contents[start:contents.index("\n    }\n", start)]


def test_the_bar_defines_the_visible_vertical_center() -> None:
    """El centro vertical descuenta el aire de la sombra por abajo."""
    contents = BAR.read_text(encoding="utf-8")

    assert "readonly property real barCenterY" in contents
    assert "Theme.shadowPad + Theme.barHeight / 2" in contents
    assert "id: barCenterV" in contents


def test_the_horizontal_groups_hang_from_the_visible_center() -> None:
    """Los seis grupos horizontales se anclan al centro de la franja."""
    contents = BAR.read_text(encoding="utf-8")

    assert contents.count("verticalCenter: barCenterV.verticalCenter") == 6
    # El reloj ya no se centra en el frame (que incluye la sombra).
    assert "anchors.centerIn: parent" not in contents


def test_only_the_vertical_middle_group_uses_the_frame_center() -> None:
    """En vertical el frame ocupa todo el alto, así que su centro sirve."""
    contents = BAR.read_text(encoding="utf-8")

    assert contents.count("verticalCenter: parent.verticalCenter") == 1


def test_the_launcher_kanji_has_no_permanent_background() -> None:
    """El kanji va limpio: el círculo aparece sólo al pasar el puntero."""
    contents = LAUNCHER_BUTTON.read_text(encoding="utf-8")

    assert "root.vertical" not in contents
    assert "property bool vertical" not in contents
    card = background_card("LauncherButton.qml")
    assert "opacity: hover.hovered ? 1 : 0\n" in card
    assert "visible: opacity > 0\n" in card
    assert "hovered: hover.hovered\n" in card
    assert "hoverFill: Qt.lighter(Theme.chipHover, 1.45)\n" in card
    # Ningún otro fondo que pudiera quedarse puesto.
    assert contents.count("GlassCard {") == 1
    assert "Rectangle {" not in contents


@pytest.mark.parametrize("module", [
    "Network.qml", "BluetoothIndicator.qml",
    "PowerButton.qml", "QuickSettingsButton.qml",
])
def test_the_status_circles_lighten_on_hover(module: str) -> None:
    """Sin cristal, el círculo se aclara al pasar el puntero."""
    card = background_card(module)

    assert "fill: Qt.lighter(Theme.chipHover, 1.3)\n" in card
    assert "hoverFill: Qt.lighter(Theme.chipHover, 1.45)\n" in card
    if "active:" in card:
        assert "activeHoverFill: Qt.lighter(Theme.m3Primary, 1.08)\n" in card


def test_the_power_profile_keeps_its_graded_color() -> None:
    """Equilibrado queda a medio camino del acento, también en hover."""
    card = background_card("PowerProfile.qml")

    assert "fill: root.fillColor\n" in card
    assert "? Qt.lighter(root.fillColor, 1.08)" in card
    assert ": Qt.lighter(Theme.chipHover, 1.45)" in card
    # `active` pintaría m3Primary pleno: sólo vale para los shaders.
    assert "active: (Theme.liquidGlass || Theme.comic) && root.tone >= 0.5\n" in card


def test_the_glass_card_uses_the_hover_tones_it_is_given() -> None:
    """Los tonos propios se pintan; por defecto son los de siempre."""
    card = (REPOSITORY_ROOT / "components" / "GlassCard.qml").read_text(
        encoding="utf-8")

    assert "property color hoverFill: Theme.chipHover\n" in card
    assert "property color activeHoverFill: Theme.m3Primary\n" in card
    assert "(root.active ? root.activeHoverFill : root.hoverFill)" in card


def test_the_horizontal_ends_keep_a_margin_from_the_lip() -> None:
    """El lanzador y el apagado no se pegan al filo del labio."""
    contents = BAR.read_text(encoding="utf-8")

    # La compensación del labio vive en un inset propio: Caparazón lo
    # arrastra (radiusTop) y Cápsula lo suelta (0), porque su esquinas
    # convexas no se comen el aire de los extremos.
    assert "readonly property int edgeInset: bar.capsule ? 0 : Theme.radiusTop" in contents
    assert "readonly property int edgeMargin: Theme.shadowPad" in contents
    assert "+ bar.edgeInset + Theme.padH" in contents
    # Un margen por extremo; el valor ya descuenta el labio del trazo.
    assert contents.count("Margin: bar.edgeMargin") == 2
