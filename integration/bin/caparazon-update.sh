#!/bin/bash
# Actualiza la shell: pull --ff-only, reinstala y reinicia quickshell.
# Uso: caparazon-update.sh <repo> <shell> [rama]
#
# Se lanza desde una unidad transitoria (systemd-run --user) para que el
# reinicio de la shell no mate al propio actualizador. Todo queda en
# ~/.cache/caparazon/update.log.
#
# Códigos: 2 cambios locales, 3 sin repositorio, 4 el pull falló, 5 la shell no
# arranca tras actualizar, 75 hay otra ejecución en marcha.
set -u

repo=${1:-}
shell=${2:-}
branch=${3:-main}

log_dir="${XDG_CACHE_HOME:-$HOME/.cache}/caparazon"
mkdir -p "$log_dir"
log="$log_dir/update.log"
exec >>"$log" 2>&1

echo "[$(date -Is)] actualizar $repo ($branch) -> $shell"

if [ -z "$repo" ] || [ ! -d "$repo/.git" ]; then
    echo "sin repositorio en $repo"
    exit 3
fi

export GIT_TERMINAL_PROMPT=0

# El mismo cerrojo que install.sh, que lo hereda: así el pull tampoco coincide
# con otra instalación.
exec 9<"$HOME"
flock -n -E 75 9
case $? in
    0) ;;
    75)
        echo "hay otra instalación o desinstalación en marcha; no se toca nada"
        exit 75
        ;;
    *) echo "AVISO: sin cerrojo: este sistema de archivos no lo admite" ;;
esac
export CAPARAZON_CERROJO=9

# Cambios locales: veto. Actualizar con ellos puede romper la shell
# (parches manuales que luego chocan con lo traído); la shell sugiere
# reescribirlos antes (stash o checkout) y el botón queda en pausa.
if [ -n "$(git -C "$repo" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
    echo "cambios locales sin commit; no se toca nada"
    exit 2
fi

if ! git -C "$repo" pull --ff-only origin "$branch" 9<&-; then
    # Historial divergente (p. ej. una reescritura con force-push en el
    # remoto): el árbol ya se comprobó limpio arriba, así que el clon se
    # pone sobre el remoto. Lo que hubiera en local no se pierde: queda
    # en una rama de respaldo antes del reset.
    echo "pull no fue fast-forward; intentando recuperación"
    if ! git -C "$repo" fetch origin "$branch" 9<&-; then
        echo "el pull falló"
        exit 4
    fi
    git -C "$repo" branch -f caparazon-respaldo-antes-de-actualizar HEAD
    if ! git -C "$repo" reset --hard "origin/$branch"; then
        echo "el pull falló"
        exit 4
    fi
    echo "clon puesto sobre origin/$branch (respaldo: caparazon-respaldo-antes-de-actualizar)"
fi

if [ -x "$repo/install.sh" ]; then
    if ! "$repo/install.sh"; then
        echo "install.sh falló; la shell se reinicia con lo que haya"
    fi
fi

# La shell es de su servicio: matarla para lanzar otra desde aquí la dejaría en
# la unidad de este script, y systemd se la llevaría al acabar.
if systemctl --user cat caparazon-shell.service >/dev/null 2>&1; then
    # Los reinicios a propósito no cuentan para el límite de arranques.
    systemctl --user reset-failed caparazon-shell.service 2>/dev/null
    if grep -q "/caparazon-shell.service" "${CAPARAZON_CGROUP:-/proc/self/cgroup}" 2>/dev/null; then
        # Sin systemd-run este script vive dentro del servicio y se va con él:
        # se deja encargado, y si falla responde el OnFailure= de la unidad.
        echo "reinicio de la shell encargado a systemd"
        systemctl --user --no-block restart caparazon-shell.service
        exit
    fi
    systemctl --user restart caparazon-shell.service
    for _ in 1 2 3 4 5; do
        sleep 1
        if ! systemctl --user is-active --quiet caparazon-shell.service; then
            echo "la shell no arranca: systemctl --user status caparazon-shell.service"
            panels="${XDG_DATA_HOME:-$HOME/.local/share}/caparazon/backup/paneles/paneles.py"
            [ ! -f "$panels" ] || python3 -B "$panels" asegurar
            exit 5
        fi
    done
    echo "shell reiniciada por systemd"
    exit 0
fi

# Sólo para instalaciones sin servicio: con él habría dos quickshell a la vez.
if [ -n "$shell" ]; then
    pkill -f "quickshell -p $shell" 2>/dev/null
    sleep 0.5
    env -u CAPARAZON_CERROJO setsid quickshell -p "$shell" -d >/dev/null 2>&1 9<&- &
    echo "shell relanzada a mano"
fi
