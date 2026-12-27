import Quickshell
import Quickshell.Io
import QtQuick

// Watcher único del compositor: un solo proceso caparazon-wm vigila ventanas
// y escritorios, y cada línea se entrega al servicio que indica su etiqueta.
Item {
    id: root
    visible: false

    required property var windowsService
    required property var workspacesService

    function dispatch(message) {
        if (!message || typeof message !== "object")
            return;
        if (message.type === "windows")
            root.windowsService.applyState(message.state);
        else if (message.type === "workspaces")
            root.workspacesService.applyState(message.state);
    }

    Process {
        id: watcher
        running: true
        command: ["caparazon-wm", "watch"]
        stdout: SplitParser {
            onRead: function(line) {
                if (!line || line.length === 0)
                    return;
                try {
                    root.dispatch(JSON.parse(line));
                } catch (e) { }
            }
        }
        // Y no onExited: si el comando ni siquiera arranca, no hay salida.
        onRunningChanged: {
            if (!running)
                restartTimer.restart();
        }
    }

    // De este proceso dependen el dock y los escritorios: si muere, se
    // relanza. La espera evita un bucle rápido si falla nada más arrancar.
    Timer {
        id: restartTimer
        interval: 3000
        onTriggered: {
            if (!watcher.running)
                watcher.running = true;
        }
    }
}
