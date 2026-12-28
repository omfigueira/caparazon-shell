import Quickshell
import Quickshell.Services.Notifications
import Quickshell.Wayland
import Quickshell.Widgets
import QtQuick
import QtQuick.Effects
import "../../theme"
import "../../components"
import "../icons"

// Tarjeta flotante con el texto completo del aviso, arriba a la derecha del
// monitor principal. Complementa al chip de la barra, que en vertical sólo
// enseña el icono y en modo dinámico queda oculto.
//
// La caducidad la lleva el chip: al vencer cierra la notificación y la
// tarjeta se va con ella. Con el puntero encima se queda hasta que sale,
// por eso guarda una copia de los datos en vez de leer el objeto vivo.
PanelWindow {
    id: root

    property var server: null
    // "No molestar": igual que el chip, no se dibuja nada.
    property bool suppressed: false

    readonly property var values: server && server.trackedNotifications
        ? server.trackedNotifications.values
        : []
    readonly property var notification: values && values.length > 0
        ? values[values.length - 1]
        : null

    property bool open: false
    property string appName: ""
    property string summary: ""
    property string body: ""
    property string image: ""
    property string appIcon: ""
    property string desktopEntry: ""
    property bool critical: false

    readonly property int cardWidth: 340
    readonly property int pad: 24
    readonly property int gap: Theme.floatingGap

    // Una barra dinámica no reserva franja: se le deja su sitio para que no
    // salga encima de la tarjeta.
    function dynamicBarSpace(edge) {
        return !ShellLayout.effectiveBarAnchored
            && ShellLayout.effectiveBarPosition === edge
            ? Theme.barHeight + ShellLayout.barFloatingGap : 0;
    }

    function capture() {
        const n = root.notification;
        if (!n)
            return;
        root.appName = String(n.appName || "");
        root.summary = String(n.summary || "");
        root.body = String(n.body || "");
        // Hay apps que mandan como imagen el nombre de un icono del tema: va
        // por el resolvedor, que tiene respaldo si el icono no existe.
        const image = String(n.image || "");
        const themed = image.startsWith("image://icon/");
        root.image = themed ? "" : image;
        root.appIcon = String(n.appIcon
            || (themed ? image.slice("image://icon/".length) : ""));
        root.desktopEntry = String(n.desktopEntry || "");
        root.critical = n.urgency === NotificationUrgency.Critical;
    }

    function close() {
        root.open = false;
        if (root.notification)
            root.notification.dismiss();
    }

    // Mismo lanzador que el historial de avisos.
    readonly property string openAppScript: decodeURIComponent(
        String(Qt.resolvedUrl("../secondmenu/openapp.sh")).replace(/^file:\/\//, ""))

    function activate() {
        if (root.desktopEntry.length > 0)
            Quickshell.execDetached(["bash", root.openAppScript, root.desktopEntry]);
        root.close();
    }

    onNotificationChanged: {
        if (root.notification) {
            root.capture();
            root.open = !root.suppressed;
        } else if (!cardHover.hovered) {
            root.open = false;
        }
    }
    onSuppressedChanged: if (root.suppressed) root.open = false

    // Una app puede actualizar su aviso sin mandar otro (progreso, chats).
    Connections {
        target: root.notification
        function onSummaryChanged() { root.capture(); }
        function onBodyChanged() { root.capture(); }
        function onImageChanged() { root.capture(); }
    }

    property real presence: root.open ? 1 : 0
    Behavior on presence {
        NumberAnimation { duration: Theme.dur; easing.type: Easing.OutCubic }
    }

    screen: ShellLayout.primaryScreen
    // Sólo existe en pantalla mientras hay algo que enseñar.
    visible: root.open || root.presence > 0
    anchors { top: true; right: true }
    // La ventana es mayor que la tarjeta: el aire alberga la sombra.
    margins {
        top: root.gap - root.pad + root.dynamicBarSpace("top")
        right: root.gap - root.pad + root.dynamicBarSpace("right")
    }
    implicitWidth: root.cardWidth + root.pad * 2
    implicitHeight: card.height + root.pad * 2
    exclusiveZone: 0
    focusable: false
    color: "transparent"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "caparazon-notification"

    // El aire de la sombra deja pasar los clics.
    mask: Region { item: card }

    Item {
        id: card
        x: root.pad
        y: root.pad
        width: root.cardWidth
        height: Math.max(tile.height, texts.implicitHeight) + 28
        opacity: root.presence
        transform: Translate { x: (1 - root.presence) * 20 }

        RectangularShadow {
            anchors.fill: parent
            radius: surface.radius
            blur: 18
            offset: Qt.vector2d(0, 4)
            color: Qt.alpha(Theme.shadowColor, Theme.shadowOpacity)
        }

        Rectangle {
            id: surface
            anchors.fill: parent
            radius: Theme.radius
            color: Theme.surface
            border.width: root.critical || ShellLayout.shellAccentBorder
                ? Theme.shellOutlineWidth : 1
            border.color: root.critical
                ? Theme.m3Error
                : (ShellLayout.shellAccentBorder
                    ? Theme.m3Primary : Theme.m3OutlineVariant)
            layer.enabled: Theme.liquidGlass
            layer.effect: LiquidGlass {
                uW: surface.width
                uH: surface.height
                // Más opaca que los menús: se lee sobre cualquier ventana.
                glassAlpha: 0.92
            }
        }

        HoverHandler {
            id: cardHover
            onHoveredChanged: if (!hovered && !root.notification)
                root.open = false
        }

        MouseArea {
            anchors.fill: parent
            cursorShape: root.desktopEntry.length > 0
                ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: root.activate()
        }

        // Imagen del aviso (avatar, carátula) o, si no trae, icono de la app.
        ClippingRectangle {
            id: tile
            x: 14
            y: 14
            width: 40
            height: 40
            radius: 10
            color: Qt.alpha(root.critical ? Theme.m3Error : Theme.m3Primary, 0.24)

            readonly property bool hasImage: root.image.length > 0
                && picture.status !== Image.Error

            Image {
                id: picture
                anchors.fill: parent
                visible: tile.hasImage
                source: root.image
                sourceSize.width: 80
                sourceSize.height: 80
                fillMode: Image.PreserveAspectCrop
            }

            Image {
                anchors.centerIn: parent
                width: 24
                height: 24
                visible: !tile.hasImage
                source: IconResolver.notificationIcon(
                        root.appIcon, root.desktopEntry, root.appName)
                    || IconResolver.firstOf([
                        "notifications-symbolic",
                        "dialog-information-symbolic",
                        "preferences-desktop-notification"
                    ])
                sourceSize.width: 48
                sourceSize.height: 48
                fillMode: Image.PreserveAspectFit
            }
        }

        Column {
            id: texts
            anchors.left: tile.right
            anchors.leftMargin: 12
            anchors.right: parent.right
            anchors.rightMargin: 14
            y: 14
            spacing: 2

            // El texto viene de fuera: PlainText evita que un aviso meta
            // HTML o cargue imágenes remotas.
            Text {
                width: parent.width - 24
                text: root.appName || "Sistema"
                textFormat: Text.PlainText
                color: Theme.textDim
                font.family: Theme.fontUI
                font.pixelSize: 11
                elide: Text.ElideRight
                maximumLineCount: 1
            }

            Text {
                width: parent.width
                text: root.summary || root.body || "Notificación"
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.fontUI
                font.pixelSize: 13
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
                elide: Text.ElideRight
                maximumLineCount: 2
            }

            Text {
                width: parent.width
                visible: root.summary !== "" && root.body !== ""
                text: root.body
                textFormat: Text.PlainText
                color: Theme.textDim
                font.family: Theme.fontUI
                font.pixelSize: 12
                wrapMode: Text.Wrap
                elide: Text.ElideRight
                maximumLineCount: 6
            }
        }

        Item {
            id: closeButton
            anchors.top: parent.top
            anchors.right: parent.right
            anchors.margins: 8
            width: 24
            height: 24

            Rectangle {
                anchors.fill: parent
                radius: 12
                color: Theme.chipHover
                visible: closeHover.hovered
            }

            Text {
                anchors.centerIn: parent
                text: "✕"
                color: closeHover.hovered ? Theme.text : Theme.textDim
                font.family: Theme.fontUI
                font.pixelSize: 11
            }

            HoverHandler {
                id: closeHover
                cursorShape: Qt.PointingHandCursor
            }

            MouseArea {
                anchors.fill: parent
                onClicked: root.close()
            }
        }
    }
}
