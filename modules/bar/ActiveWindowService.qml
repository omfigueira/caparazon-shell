import Quickshell
import Quickshell.Io
import QtQuick
import "../../theme"

// Ventanas de toda la shell, en una sola instancia: caparazon-wm expone su
// estado (KWin vía el caché del puente o niri vía IPC) con el mismo shape.
// Aquí sólo está la lectura inicial; los cambios los trae CompositorWatcher.
Item {
    id: root
    visible: false

    property string appId: ""
    property string title: ""
    property var windowAppIds: []

    function applyState(doc) {
        if (!doc || typeof doc !== "object")
            return;
        if (typeof doc.appId === "string")
            root.appId = doc.appId;
        if (typeof doc.title === "string")
            root.title = doc.title;
        if (Array.isArray(doc.appIds))
            root.windowAppIds = doc.appIds;
        if (typeof doc.fullscreen === "boolean")
            GameMode.fullscreen = doc.fullscreen;
    }

    Process {
        id: fetch
        command: ["caparazon-wm", "windows"]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    root.applyState(JSON.parse(text));
                } catch (e) {
                    console.log("caparazon: fallo al parsear ventanas:", e);
                }
            }
        }
    }

    // Respaldo: si tras arrancar aún no llegó lista de ventanas, reintenta.
    Timer {
        interval: 3000
        running: true
        onTriggered: {
            if (root.windowAppIds.length === 0 && !fetch.running)
                fetch.running = true;
        }
    }

    Component.onCompleted: {
        console.log("ActiveWindowService init");
        if (!fetch.running)
            fetch.running = true;
    }
}
