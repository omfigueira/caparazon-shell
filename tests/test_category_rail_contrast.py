"""El raíl de categorías tiene que verse sobre la tarjeta.

La tarjeta del menú y la del submenú se pintan con `Theme.surface`, que es
el tono más bajo de superficie. El raíl usaba `Theme.m3SurfaceContainerLow`,
un tono casi idéntico: entre `#21191f` (raíl) y `#181117` (tarjeta) el
contraste da 1.08:1, así que la sección de categorías se perdía contra el
fondo y el menú y el submenú parecían no tener raíl.

El raíl tiene que ser un contenedor elevado. Sin borde: el color del
contenedor ya lo separa de la tarjeta y el borde lo sobraba.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
APP_MENU = REPOSITORY_ROOT / "modules" / "appmenu" / "AppMenu.qml"
SECOND_MENU = REPOSITORY_ROOT / "modules" / "secondmenu" / "SecondMenu.qml"
RAIL_BUTTON = REPOSITORY_ROOT / "modules" / "appmenu" / "RailButton.qml"

GLASS_CARD = REPOSITORY_ROOT / "components" / "GlassCard.qml"

RAIL_PROPERTIES = re.compile(r"id:\s*rail\b[^\n]*\n(.*?)\n\s*Column\s*\{", re.DOTALL)


def rail_properties(menu: Path) -> str:
    """Devuelve las propiedades propias del raíl de categorías."""
    contents = menu.read_text(encoding="utf-8")
    match = RAIL_PROPERTIES.search(contents)

    assert match is not None, f"{menu.name} no tiene raíl"
    return match.group(1)


@pytest.mark.parametrize("menu", [APP_MENU, SECOND_MENU], ids=lambda path: path.name)
def test_the_category_rail_does_not_use_the_lowest_surface(menu: Path) -> None:
    """`m3SurfaceContainerLow` se confunde con el fondo de la tarjeta."""
    properties = rail_properties(menu)

    assert "m3SurfaceContainerLow" not in properties


@pytest.mark.parametrize("menu", [APP_MENU, SECOND_MENU], ids=lambda path: path.name)
def test_the_category_rail_is_a_raised_container(menu: Path) -> None:
    """El raíl se apoya en un tono de superficie por encima de la tarjeta."""
    properties = rail_properties(menu)
    card = GLASS_CARD.read_text(encoding="utf-8")

    # El tono lo pone la GlassCard del fondo, que cubre todo el raíl.
    background = properties[properties.index("GlassCard {"):]
    assert "anchors.fill: parent" in background
    assert "radius: rail.radius" in background
    assert re.search(r"\bfill: Theme\.chip\n", background) is not None
    # Sin cristal, GlassCard pinta ese relleno tal cual.
    flat = re.search(
        r"color: root\.glass && !GameMode\.active\s*\? Theme\.\w+\s*:(.*?)\n\s*\n", card, re.DOTALL
    )
    assert flat is not None
    assert "root.fill" in flat.group(1)


@pytest.mark.parametrize("menu", [APP_MENU, SECOND_MENU], ids=lambda path: path.name)
def test_the_category_rail_has_no_border(menu: Path) -> None:
    """El color del contenedor basta; el borde estorba."""
    properties = rail_properties(menu)

    assert "border.width" not in properties
    assert "border.color" not in properties


def assert_selection_only_tints_with_glass(tint: str) -> None:
    """La selección cambia el tinte sólo con cristal, y a m3OnPrimary."""
    condition, _, rest = tint.partition("?")
    selected, _, normal = rest.partition(":")

    assert condition.strip() == "Theme.liquidGlass && root.selected"
    assert selected.strip() == "Theme.m3OnPrimary"
    # La rama que ven los demás estilos no sabe nada de la selección.
    assert "selected" not in normal
    assert "m3OnPrimary" not in normal
    assert "hover.hovered ? Theme.iconTintHover : Theme.iconTintMuted" in normal


def test_the_selected_category_icon_keeps_the_default_tint() -> None:
    """Sin cristal, la selección no re-tiñe el icono: sigue en su gris."""
    contents = RAIL_BUTTON.read_text(encoding="utf-8")
    tint = re.search(r"colorizationColor:(.*?)\n\s*\}", contents, re.DOTALL)

    assert tint is not None
    assert_selection_only_tints_with_glass(tint.group(1))


def test_the_rail_glyph_uses_the_icon_tint() -> None:
    """El kanji del raíl se tiñe como el icono, no como la selección."""
    contents = RAIL_BUTTON.read_text(encoding="utf-8")
    glyph = re.search(
        r"text:\s*root\.glyph\s*color:(.*?)\n\s*font\.", contents, re.DOTALL
    )

    assert glyph is not None
    assert_selection_only_tints_with_glass(glyph.group(1))


def test_the_selected_category_pill_keeps_the_accent() -> None:
    """La píldora de selección sigue siendo la de acento."""
    contents = RAIL_BUTTON.read_text(encoding="utf-8")
    pill = re.search(r"GlassCard \{(.*?)\n\s*\n", contents, re.DOTALL)

    assert pill is not None
    # `active` es el acento de GlassCard. Un icono sin tinte (el logo de la
    # distro) va sobre el tono de hover para conservar sus colores.
    assert "active: root.selected && root.tint" in pill.group(1)
    assert "(root.selected && !root.tint)" in pill.group(1)
    assert "opacity: root.selected || hover.hovered ? 1 : 0" in pill.group(1)

    card = GLASS_CARD.read_text(encoding="utf-8")
    assert re.search(r"root\.active\s*\?[^:]*Theme\.m3Primary", card) is not None
    assert "accentFill: root.active ? 1.0 : 0.0" in card
