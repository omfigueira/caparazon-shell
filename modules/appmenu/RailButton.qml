import Quickshell
import Quickshell.Widgets
import QtQuick
import QtQuick.Effects
import "../../theme"
import "../../components"
import "../icons"

// Botón de la barra lateral del menú: sólo icono, como el resto del shell.
Item {
    id: root

    property string icon: "application-x-executable"
    property bool selected: false
    // false = se muestra el icono con sus colores originales (logo de la distro)
    property bool tint: true
    // Si no está vacío, pinta un glifo de texto en vez del icono (kanji 猫).
    property string glyph: ""

    signal activated()

    implicitWidth: 36
    implicitHeight: 32

    // La selección y el hover comparten capa y aparecen animando la opacidad:
    // animar el color pasando por "transparent" ennegrecía el fondo a mitad
    // de fundido. Con cristal, el seleccionado usa el acento claro con icono
    // oscuro y el hover, vidrio oscuro teñido; sin cristal, la píldora es
    // m3Primary / chipHover y el icono conserva su tinte de siempre.
    GlassCard {
        anchors.fill: parent
        radius: ShellLayout.retroRadius(11)
        fill: Theme.chipHover
        // Sin cristal, el logo sin tinte también se selecciona con el acento.
        hoverFill: root.selected ? Theme.m3Primary : Theme.chipHover
        active: root.selected && root.tint
        hovered: hover.hovered || (root.selected && !root.tint)
        opacity: root.selected || hover.hovered ? 1 : 0
        visible: opacity > 0
        bevel: 5

        Behavior on opacity {
            NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic }
        }
    }

    HoverHandler {
        id: hover
        cursorShape: Qt.PointingHandCursor
    }

    IconImage {
        anchors.centerIn: parent
        visible: root.glyph === ""
        implicitSize: 18
        source: IconResolver.source(root.icon, "application-x-executable")
        layer.enabled: root.tint
        layer.effect: MultiEffect {
            colorization: 1.0
            colorizationColor: Theme.liquidGlass && root.selected
                ? Theme.m3OnPrimary
                : (hover.hovered ? Theme.iconTintHover : Theme.iconTintMuted)
        }
    }

    Text {
        anchors.centerIn: parent
        visible: root.glyph !== ""
        text: root.glyph
        color: Theme.liquidGlass && root.selected
            ? Theme.m3OnPrimary
            : (hover.hovered ? Theme.iconTintHover : Theme.iconTintMuted)
        font.family: Theme.fontJP
        font.pixelSize: 17
        font.weight: Font.DemiBold
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        cursorShape: Qt.PointingHandCursor
        onClicked: root.activated()
    }
}
