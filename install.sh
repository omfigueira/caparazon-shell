#!/bin/bash
# Caparazon — instalador de la shell de escritorio.
#
#   ./install.sh [opciones] [instalar|desinstalar]
#                             instala la shell, el puente de escritorios, el
#                             arranque automatico y el tema accent-theme
#   ./install.sh --simular    lista lo que cambiaria, sin escribir nada
#   ./install.sh desinstalar  quita lo que instalo este script y devuelve los
#                             archivos y atajos que habia antes
#
# El instalador no exige KDE ni niri: se adapta a la sesion actual.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
SHELL_DIR="$CONFIG_HOME/quickshell/caparazon"
AUTOSTART_DIR="$CONFIG_HOME/autostart"
BIN_DIR="$HOME/.local/bin"
# El lanzador caparazon-wm busca aqui su modulo: ../lib/caparazon-wm.
WM_LIB_DIR="$HOME/.local/lib/caparazon-wm"
UPDATE_CONF="$CONFIG_HOME/caparazon/update.conf"
BRIDGE_LOG="/tmp/ezku-desktops.log"
KWIN_DIR="$HOME/.local/share/kwin/scripts/ezkudesktops/contents/code"
APP_THEME_SOURCE_DIR="$REPO/integration/theme/app-theme"
APP_THEME_CONFIG_DIR="$CONFIG_HOME/caparazon/app-theme"

# Originales de todo lo que se toca, para que `desinstalar` pueda devolverlos.
STATE_DIR="$DATA_HOME/caparazon"
BACKUP_DIR="$STATE_DIR/backup"
INSTALL_LIB="$REPO/integration/install"
INSTALL_CONF="$CONFIG_HOME/caparazon/install.conf"
SHORTCUTS_FILE="$CONFIG_HOME/kglobalshortcutsrc"
SYSTEMD_USER_DIR="$CONFIG_HOME/systemd/user"

# Versiones minimas. El JSON de matugen cambio en la 4 y el motor lee ese.
MIN_QUICKSHELL="0.3"
MIN_MATUGEN="4.0"
# matugen propio, fuera del PATH: la 4 no es compatible con los scripts hechos
# para la 3, asi que nunca se pide actualizar el del sistema.
PRIVATE_MATUGEN="$STATE_DIR/bin/matugen"
FEDORA_COPR="duxlabs/dux-repo"

ACCENT_THEME_UPSTREAM="https://github.com/ezku100/accent-theme.git"
ACCENT_THEME_REPO="${ACCENT_THEME_REPO:-$ACCENT_THEME_UPSTREAM}"
# Commit revisado del motor: es codigo de terceros que se ejecuta solo, asi que
# no se sigue su rama. Con otro repositorio se usa lo que traiga.
if [ "$ACCENT_THEME_REPO" = "$ACCENT_THEME_UPSTREAM" ]; then
    ACCENT_THEME_REF="${ACCENT_THEME_REF:-33e713d8e0e2366cc6c946ac77228468c93b3682}"
else
    ACCENT_THEME_REF="${ACCENT_THEME_REF:-}"
fi
ACCENT_THEME_SOURCE="${ACCENT_THEME_SOURCE:-$DATA_HOME/accent-theme/source}"
ACCENT_THEME_BIN="$BIN_DIR/accent-theme"
ACCENT_THEME_UNIT="$SYSTEMD_USER_DIR/accent-theme.service"
PANELS_UNIT="$SYSTEMD_USER_DIR/caparazon-paneles.service"
# La capa que limita el motor a los colores de Caparazon se ejecuta desde una
# copia: el vigilante no puede depender de donde este el repositorio.
ACCENT_LAYER="$REPO/integration/theme/accent_caparazon.py"
ACCENT_LAYER_DIR="$STATE_DIR/motor"
APP_THEME_PATHS="$REPO/integration/theme/rutas-apps.txt"
ACCENT_THEME_DESCRIPTOR="$REPO/integration/theme/accent-theme.toml"
ACCENT_THEME_DESCRIPTOR_OLED="$REPO/integration/theme/accent-theme-oled.toml"
ACCENT_THEME_DESCRIPTOR_PERLA="$REPO/integration/theme/accent-theme-perla.toml"
ACCENT_THEME_DESCRIPTOR_GHOST="$REPO/integration/theme/accent-theme-ghost.toml"
ACCENT_THEME_DESCRIPTOR_MAMBA_NEGRA="$REPO/integration/theme/accent-theme-mamba-negra.toml"
ACCENT_THEME_DESCRIPTOR_LIQUID_GLASS="$REPO/integration/theme/accent-theme-liquid-glass.toml"
ACCENT_THEME_DESCRIPTOR_COMIC="$REPO/integration/theme/accent-theme-comic.toml"
ACCENT_THEME_DESCRIPTOR_VIDRIO_MAMBA="$REPO/integration/theme/accent-theme-vidrio-mamba.toml"
ACCENT_THEME_DESCRIPTOR_TINTA_MAMBA="$REPO/integration/theme/accent-theme-tinta-mamba.toml"
ACCENT_THEME_DESCRIPTOR_CRISTAL_ANIME="$REPO/integration/theme/accent-theme-cristal-anime.toml"
ACCENT_THEME_DESCRIPTOR_MAMBA_ANIME="$REPO/integration/theme/accent-theme-mamba-anime.toml"
ACCENT_THEME_DESCRIPTOR_PIXEL="$REPO/integration/theme/accent-theme-pixel.toml"
ACCENT_THEME_DESCRIPTOR_PIXEL_MAMBA="$REPO/integration/theme/accent-theme-pixel-mamba.toml"
ACCENT_THEME_DESCRIPTOR_NEON="$REPO/integration/theme/accent-theme-neon.toml"
ACCENT_THEME_DESCRIPTOR_ACUARELA="$REPO/integration/theme/accent-theme-acuarela.toml"
ACCENT_THEME_DESCRIPTOR_ACUARELA_MAMBA="$REPO/integration/theme/accent-theme-acuarela-mamba.toml"
ACCENT_THEME_DESCRIPTOR_CRT="$REPO/integration/theme/accent-theme-crt.toml"
ACCENT_THEME_DESCRIPTOR_TELA="$REPO/integration/theme/accent-theme-tela.toml"
ACCENT_THEME_DESCRIPTOR_NEBULA="$REPO/integration/theme/accent-theme-nebula.toml"
ACCENT_THEME_DESCRIPTOR_NEVADA="$REPO/integration/theme/accent-theme-nevada.toml"
ACCENT_THEME_DESCRIPTOR_TELA_MAMBA="$REPO/integration/theme/accent-theme-tela-mamba.toml"
ACCENT_THEME_DESCRIPTOR_NEBULA_MAMBA="$REPO/integration/theme/accent-theme-nebula-mamba.toml"
ACCENT_THEME_DESCRIPTOR_NEVADA_MAMBA="$REPO/integration/theme/accent-theme-nevada-mamba.toml"
ACCENT_THEME_TOKENS="$REPO/integration/theme/required-tokens.txt"
ACCENT_THEME_TEMPLATE_DIR="$CONFIG_HOME/accent-theme/templates/caparazon-shell"
ACCENT_THEME_TEMPLATE_DIR_OLED="$CONFIG_HOME/accent-theme/templates/caparazon-shell-oled"
ACCENT_THEME_TEMPLATE_DIR_PERLA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-perla"
ACCENT_THEME_TEMPLATE_DIR_GHOST="$CONFIG_HOME/accent-theme/templates/caparazon-shell-ghost"
ACCENT_THEME_TEMPLATE_DIR_MAMBA_NEGRA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-mamba-negra"
ACCENT_THEME_TEMPLATE_DIR_LIQUID_GLASS="$CONFIG_HOME/accent-theme/templates/caparazon-shell-liquid-glass"
ACCENT_THEME_TEMPLATE_DIR_COMIC="$CONFIG_HOME/accent-theme/templates/caparazon-shell-comic"
ACCENT_THEME_TEMPLATE_DIR_VIDRIO_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-vidrio-mamba"
ACCENT_THEME_TEMPLATE_DIR_TINTA_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-tinta-mamba"
ACCENT_THEME_TEMPLATE_DIR_CRISTAL_ANIME="$CONFIG_HOME/accent-theme/templates/caparazon-shell-cristal-anime"
ACCENT_THEME_TEMPLATE_DIR_MAMBA_ANIME="$CONFIG_HOME/accent-theme/templates/caparazon-shell-mamba-anime"
ACCENT_THEME_TEMPLATE_DIR_PIXEL="$CONFIG_HOME/accent-theme/templates/caparazon-shell-pixel"
ACCENT_THEME_TEMPLATE_DIR_PIXEL_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-pixel-mamba"
ACCENT_THEME_TEMPLATE_DIR_NEON="$CONFIG_HOME/accent-theme/templates/caparazon-shell-neon"
ACCENT_THEME_TEMPLATE_DIR_ACUARELA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-acuarela"
ACCENT_THEME_TEMPLATE_DIR_ACUARELA_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-acuarela-mamba"
ACCENT_THEME_TEMPLATE_DIR_CRT="$CONFIG_HOME/accent-theme/templates/caparazon-shell-crt"
ACCENT_THEME_TEMPLATE_DIR_TELA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-tela"
ACCENT_THEME_TEMPLATE_DIR_NEBULA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-nebula"
ACCENT_THEME_TEMPLATE_DIR_NEVADA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-nevada"
ACCENT_THEME_TEMPLATE_DIR_TELA_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-tela-mamba"
ACCENT_THEME_TEMPLATE_DIR_NEBULA_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-nebula-mamba"
ACCENT_THEME_TEMPLATE_DIR_NEVADA_MAMBA="$CONFIG_HOME/accent-theme/templates/caparazon-shell-nevada-mamba"
ACCENT_THEME_INSTALLED_DESCRIPTOR="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_OLED="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-oled.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_PERLA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-perla.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_GHOST="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-ghost.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_MAMBA_NEGRA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-mamba-negra.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_LIQUID_GLASS="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-liquid-glass.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_COMIC="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-comic.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_VIDRIO_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-vidrio-mamba.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_TINTA_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-tinta-mamba.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_CRISTAL_ANIME="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-cristal-anime.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_MAMBA_ANIME="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-mamba-anime.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_PIXEL="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-pixel.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_PIXEL_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-pixel-mamba.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_NEON="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-neon.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_ACUARELA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-acuarela.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_ACUARELA_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-acuarela-mamba.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_CRT="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-crt.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_TELA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-tela.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_NEBULA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-nebula.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_NEVADA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-nevada.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_TELA_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-tela-mamba.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_NEBULA_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-nebula-mamba.toml"
ACCENT_THEME_INSTALLED_DESCRIPTOR_NEVADA_MAMBA="$CONFIG_HOME/accent-theme/templates.d/caparazon-shell-nevada-mamba.toml"
ACCENT_THEME_PALETTES=(
    "$HOME/.cache/caparazon/colors.json"
    "$HOME/.cache/caparazon/colors-oled.json"
    "$HOME/.cache/caparazon/colors-perla.json"
    "$HOME/.cache/caparazon/colors-ghost.json"
    "$HOME/.cache/caparazon/colors-mamba-negra.json"
    "$HOME/.cache/caparazon/colors-liquid-glass.json"
    "$HOME/.cache/caparazon/colors-comic.json"
    "$HOME/.cache/caparazon/colors-vidrio-mamba.json"
    "$HOME/.cache/caparazon/colors-tinta-mamba.json"
    "$HOME/.cache/caparazon/colors-cristal-anime.json"
    "$HOME/.cache/caparazon/colors-mamba-anime.json"
    "$HOME/.cache/caparazon/colors-pixel.json"
    "$HOME/.cache/caparazon/colors-pixel-mamba.json"
    "$HOME/.cache/caparazon/colors-neon.json"
    "$HOME/.cache/caparazon/colors-acuarela.json"
    "$HOME/.cache/caparazon/colors-acuarela-mamba.json"
    "$HOME/.cache/caparazon/colors-crt.json"
    "$HOME/.cache/caparazon/colors-tela.json"
    "$HOME/.cache/caparazon/colors-tela-mamba.json"
    "$HOME/.cache/caparazon/colors-nebula.json"
    "$HOME/.cache/caparazon/colors-nebula-mamba.json"
    "$HOME/.cache/caparazon/colors-nevada.json"
    "$HOME/.cache/caparazon/colors-nevada-mamba.json"
)
# Dependencias que hacen falta en cualquier compositor.
REQUIRED_THEME_DEPENDENCIES=(matugen python3 inotifywait flock git)
# kreadconfig6 viene de KDE Frameworks: solo se exige en sesiones Plasma.
KDE_ONLY_THEME_DEPENDENCIES=(kreadconfig6)
THEME_APT_PACKAGES="matugen python3 inotify-tools util-linux libkf6config-bin git"
CALENDAR_APT_PACKAGES="python3 python3-dateutil"
NIRI_RUNTIME_APT_PACKAGES="playerctl"
WAYWALLEN_LAYER_SHELL_RELEASES="https://github.com/waywallen/waywallen-display/releases/latest"
MENU_SHORTCUT_ID="net.local.quickshell-2"
MENU_SHORTCUT_KEY="Meta"

usage() {
    cat <<EOF
Uso: $(basename "$0") [opciones] [instalar|desinstalar]

  instalar     Copia la shell a $SHELL_DIR, instala el puente de
               escritorios, registra el arranque automatico y conecta el
               tema accent-theme con la paleta dinamica.
  desinstalar  Quita lo que instalo este script y devuelve los archivos, los
               paneles de Plasma y el atajo Meta que habia antes.

Opciones:
  -y, --yes    No preguntar nada: acepta copiar el dotfile de niri.
               (tambien se puede con CAPARAZON_ASSUME_YES=1)
  --simular    Lista los archivos, servicios y atajos que cambiarian y no
               escribe nada. Vale tambien con desinstalar.
  --tema-apps  Tematiza tambien otras aplicaciones (GTK, Konsole, Kate, Brave,
               Equibop, OBS...). La eleccion se recuerda al actualizar.
  --solo-caparazon
               Vuelve al valor por defecto: el color solo cambia en Caparazon.
  --sin-panel-plasma
               Valor por defecto: quita los paneles de Plasma cuando Caparazon
               ya este en marcha, guardandolos antes. Desinstalar los devuelve.
               Sirve para volver a quitarlos tras --con-panel-plasma.
  --con-panel-plasma
               Devuelve los paneles de Plasma y no hace nada mas. Con
               "instalar" detras, instala o actualiza sin quitarlos. Se
               recuerda al actualizar.
  --purgar     Con desinstalar, borra tambien tus ajustes de la shell
               (calendarios, ubicacion del clima, estilo, dock...).

Notas:
  Los originales se guardan en $BACKUP_DIR
  En Plasma instala el motor accent-theme (necesita kreadconfig6).
  En niri se lo salta y usa la paleta Material por defecto de la shell.
EOF
}

# Compositor de la sesion actual: kde, niri o unknown.
current_compositor() {
    if [ -n "${CAPARAZON_COMPOSITOR:-}" ]; then
        printf '%s\n' "$CAPARAZON_COMPOSITOR"
        return 0
    fi
    case "${XDG_CURRENT_DESKTOP:-}" in
        *KDE*) printf 'kde\n'; return 0 ;;
        *niri*) printf 'niri\n'; return 0 ;;
    esac
    if pgrep -x plasmashell >/dev/null 2>&1; then
        printf 'kde\n'
        return 0
    fi
    if pgrep -x niri >/dev/null 2>&1; then
        printf 'niri\n'
        return 0
    fi
    printf 'unknown\n'
}

is_kde_session() {
    [ "$(current_compositor)" = "kde" ]
}

# Pregunta al usuario. Sin terminal o con -y responde "si" para no romper
# las instalaciones no interactivas.
confirm() {
    local question="$1"
    local answer=""
    if [ "${ASSUME_YES:-0}" = "1" ]; then
        return 0
    fi
    printf '%s [S/n] ' "$question"
    if ! read -r answer; then
        printf '\n'
        return 0
    fi
    case "$answer" in
        [nN]*) return 1 ;;
        *) return 0 ;;
    esac
}

respaldo() {
    python3 -B "$INSTALL_LIB/respaldo.py" --carpeta "$BACKUP_DIR" "$@"
}

atajos() {
    python3 -B "$INSTALL_LIB/atajos.py" "$1" \
        --archivo "$SHORTCUTS_FILE" --carpeta "$BACKUP_DIR" "${@:2}"
}

# Un solo cerrojo para toda la ejecucion, en el descriptor 9: lo heredan los
# pasos de este script y lo suelta el nucleo, tambien con un kill -9. Los
# programas que podrian dejar algo en marcha se lanzan sin el, con `suelto`.
take_lock() {
    # Solo vale el heredado (de caparazon-update.sh) si de verdad es ese.
    [ "/proc/self/fd/9" -ef "$HOME" ] || exec 9<"$HOME"
    export CAPARAZON_CERROJO=9
    respaldo bloquear || exit
}

suelto() {
    "$@" 9<&-
}

paneles() {
    python3 -B "$INSTALL_LIB/paneles.py" --carpeta "$BACKUP_DIR" "$@"
}

# Rellena una plantilla: render ARCHIVO MARCA VALOR [MARCA VALOR]...
render() {
    local text
    text="$(<"$1")"
    shift
    while [ "$#" -gt 0 ]; do
        text="${text//"$1"/"$2"}"
        shift 2
    done
    printf '%s\n' "$text"
}

# Una ruta como argumento de ExecStart= o Exec=: con espacios, entre comillas.
# Los caracteres que ni asi son literales los rechaza require_plain_paths.
quote_path() {
    case "$1" in
        *[!A-Za-z0-9/._+:@,=-]*) printf '"%s"\n' "$1" ;;
        *) printf '%s\n' "$1" ;;
    esac
}

is_fedora() {
    local release="${CAPARAZON_OS_RELEASE:-/etc/os-release}"
    grep -qsE '^ID(_LIKE)?=.*\b(fedora|rhel)\b' "$release"
}

# Paquete de Fedora que trae cada programa.
fedora_package() {
    case "$1" in
        inotifywait) printf 'inotify-tools\n' ;;
        flock) printf 'util-linux\n' ;;
        kreadconfig6) printf 'kf6-kconfig\n' ;;
        *) printf '%s\n' "$1" ;;
    esac
}

package_installed() {
    if command -v dpkg-query >/dev/null 2>&1; then
        dpkg-query -W -f='${db:Status-Abbrev}' "$1" 2>/dev/null | grep -q '^ii'
    else
        command -v rpm >/dev/null 2>&1 && rpm -q "$1" >/dev/null 2>&1
    fi
}

# Como instalar un paquete que se llama igual en apt y en dnf.
install_hint() {
    if is_fedora; then
        printf 'En Fedora: sudo dnf install %s\n' "$1"
    else
        printf 'En PikaOS: sudo apt install %s\n' "$1"
    fi
}

# Las comprobaciones previas apuntan aqui todo lo que falta y se muestra junto.
PREFLIGHT_PROBLEMS=0

problem() {
    PREFLIGHT_PROBLEMS=$((PREFLIGHT_PROBLEMS + 1))
    echo "ERROR: $1" >&2
    shift
    local line
    for line in "$@"; do
        echo "       $line" >&2
    done
}

tool_version() {
    timeout 10 "$1" --version 2>/dev/null \
        | grep -oE '[0-9]+(\.[0-9]+)+' | head -n 1 || true
}

version_at_least() {
    [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" = "$2" ]
}

skip_version_check() {
    [ "${CAPARAZON_SKIP_VERSION_CHECK:-0}" = "1" ]
}

quickshell_problem() {
    if is_fedora; then
        problem "$1" \
            "En Fedora el paquete oficial es anterior; hay uno reciente en COPR:" \
            "  sudo dnf copr enable $FEDORA_COPR" \
            "  sudo dnf install quickshell" \
            "  sudo dnf copr disable $FEDORA_COPR" \
            "Instala solo quickshell y desactiva el COPR al acabar: con el activo," \
            "un 'dnf upgrade' posterior tambien subiria matugen a la version 4 y" \
            "romperia lo que dependa de la 3."
    else
        problem "$1" \
            "En PikaOS/Debian/Ubuntu: sudo apt install quickshell" \
            "En CachyOS/Arch: sudo pacman -S quickshell"
    fi
}

require_quickshell() {
    local version
    if skip_version_check; then
        return 0
    fi
    if ! command -v quickshell >/dev/null 2>&1; then
        quickshell_problem "quickshell no esta en el PATH."
        return 0
    fi
    version="$(tool_version quickshell)"
    if [ -z "$version" ] || ! version_at_least "$version" "$MIN_QUICKSHELL"; then
        quickshell_problem \
            "hace falta quickshell $MIN_QUICKSHELL o posterior (hay: ${version:-version desconocida})."
    fi
}

# El brillo de monitores externos (DDC/CI) lo cambia caparazon-wm con ddcutil.
# No es bloqueante: sin el la shell arranca, pero ese brillo no responde.
require_brightness_dependencies() {
    if command -v ddcutil >/dev/null 2>&1; then
        return 0
    fi
    echo "AVISO: falta ddcutil; el brillo de monitores externos (DDC/CI) no funcionara."
    if is_fedora; then
        echo "       $(install_hint ddcutil)"
    else
        echo "       En PikaOS/Debian/Ubuntu: sudo apt install ddcutil"
        echo "       En CachyOS/Arch: sudo pacman -S ddcutil"
    fi
}

require_theme_dependencies() {
    local missing=()
    local packages=()
    local dependency
    for dependency in "$@"; do
        # matugen puede ser uno privado: lo resuelve require_matugen.
        [ "$dependency" != "matugen" ] || continue
        if ! command -v "$dependency" >/dev/null 2>&1; then
            missing+=("$dependency")
            packages+=("$(fedora_package "$dependency")")
        fi
    done
    [ "${#missing[@]}" -gt 0 ] || return 0
    if is_fedora; then
        problem "faltan dependencias del tema: ${missing[*]}" \
            "En Fedora: sudo dnf install ${packages[*]}"
    else
        problem "faltan dependencias del tema: ${missing[*]}" \
            "En PikaOS: sudo apt install $THEME_APT_PACKAGES"
    fi
}

private_matugen_problem() {
    problem "$1" \
        "No actualices el matugen del sistema para esto: la version 4 cambia su" \
        "salida y rompe scripts y programas hechos para la 3." \
        "Deja una copia privada de matugen 4 (fuera del PATH) en:" \
        "  $PRIVATE_MATUGEN" \
        "o indica otra ruta: MATUGEN=/ruta/a/matugen ./install.sh" \
        "Binarios: https://github.com/InioX/matugen/releases"
}

# Deja en MATUGEN_BIN el matugen que usara el motor. Por orden: $MATUGEN, el de
# la instalacion anterior, el privado y, si ya es valido, el del sistema.
MATUGEN_BIN=""
require_matugen() {
    local version saved
    saved="$(read_install_conf matugen)"
    if [ -n "${MATUGEN:-}" ]; then
        MATUGEN_BIN="$(command -v "$MATUGEN" 2>/dev/null || true)"
        if [ -z "$MATUGEN_BIN" ]; then
            private_matugen_problem "MATUGEN=$MATUGEN no es un ejecutable."
            return 0
        fi
        MATUGEN_BIN="$(realpath -s "$MATUGEN_BIN")"
    elif [ -n "$saved" ] && [ -x "$saved" ]; then
        MATUGEN_BIN="$saved"
    elif [ -x "$PRIVATE_MATUGEN" ]; then
        MATUGEN_BIN="$PRIVATE_MATUGEN"
    else
        MATUGEN_BIN="$(command -v matugen 2>/dev/null || true)"
    fi
    if [ -z "$MATUGEN_BIN" ]; then
        private_matugen_problem "falta matugen $MIN_MATUGEN o posterior."
        return 0
    fi
    if skip_version_check; then
        return 0
    fi
    version="$(tool_version "$MATUGEN_BIN")"
    if [ -z "$version" ] || ! version_at_least "$version" "$MIN_MATUGEN"; then
        private_matugen_problem \
            "el tema necesita matugen $MIN_MATUGEN o posterior y $MATUGEN_BIN es ${version:-de version desconocida}."
    fi
}

require_calendar_dependencies() {
    if python3 -c "import dateutil" >/dev/null 2>&1; then
        return 0
    fi
    if is_fedora; then
        problem "falta python3-dateutil para el calendario de Google." \
            "En Fedora: sudo dnf install python3 python3-dateutil"
    else
        problem "falta python3-dateutil para el calendario de Google." \
            "En PikaOS: sudo apt install $CALENDAR_APT_PACKAGES"
    fi
}

# Comillas, $, % o \ significan otra cosa en las unidades de systemd y en los
# .desktop: mejor no instalar que dejar un servicio apuntando a otro sitio.
require_plain_paths() {
    local path
    for path in "$ACTIVE_SHELL_DIR" "$HOME" "$MATUGEN_BIN"; do
        case "$path" in
            *[\"\\\$\`%]*|*[[:cntrl:]]*)
                problem "no se puede instalar con esta ruta: $path" \
                    "Tiene comillas, \$, %, \\ o caracteres de control."
                ;;
        esac
    done
}

# La carpeta de la shell se reemplaza entera: el repositorio no puede ser ella.
require_separate_repository() {
    [ "$ACTIVE_SHELL_DIR" = "$SHELL_DIR" ] && [ ! -L "$SHELL_DIR" ] || return 0
    case "$(realpath "$REPO")/" in
        "$(realpath -m "$SHELL_DIR")"/*)
            problem "el repositorio esta en la carpeta de destino: $SHELL_DIR" \
                "Clonalo en otro sitio y ejecuta install.sh desde alli."
            ;;
    esac
}

# Todo lo que puede impedir la instalacion se mira antes de tocar el disco.
preflight() {
    require_quickshell
    require_brightness_dependencies
    require_calendar_dependencies
    if is_kde_session; then
        require_theme_dependencies "${REQUIRED_THEME_DEPENDENCIES[@]}" \
            "${KDE_ONLY_THEME_DEPENDENCIES[@]}"
        require_matugen
    fi
    require_plain_paths
    require_separate_repository
}

# Dependencias que sólo usa la sesión niri. No son bloqueantes: sin ellas la
# shell arranca, pero se pierden las teclas multimedia y el fondo de Waywallen.
require_niri_runtime_dependencies() {
    if ! command -v playerctl >/dev/null 2>&1; then
        echo "AVISO: las teclas multimedia de niri necesitan playerctl."
        echo "       $(install_hint "$NIRI_RUNTIME_APT_PACKAGES")"
    fi
    if ! command -v waywallen-layer-shell >/dev/null 2>&1; then
        echo "AVISO: el fondo de pantalla de Waywallen en niri necesita waywallen-layer-shell."
        echo "       Descarga el release para tu arquitectura de:"
        echo "       $WAYWALLEN_LAYER_SHELL_RELEASES"
        echo "       e instálalo en ~/.local/bin/waywallen-layer-shell."
    fi
}

# Trae cambios solo si la rama sigue a una remota: en una rama local
# `git pull` falla y cortaria la instalacion.
pull_if_tracking() {
    local dir="$1"
    if git -C "$dir" rev-parse --verify --quiet '@{upstream}' >/dev/null 2>&1; then
        suelto git -C "$dir" pull --ff-only
    else
        echo "       $dir: la rama no sigue a ninguna remota; se usa como esta."
    fi
}

update_repository() {
    [ -d "$REPO/.git" ] || return 0
    echo "Actualizando el repositorio local"
    pull_if_tracking "$REPO"
}

install_shell() {
    echo "Instalando la shell en $SHELL_DIR"
    mkdir -p "$SHELL_DIR"
    cp -r "$REPO/shell.qml" "$REPO/modules" "$REPO/theme" \
        "$REPO/components" "$REPO/assets" "$SHELL_DIR/"
    # El lanzador lo ejecuta systemd como ExecStart. Sin el, el servicio
    # falla con 203/EXEC, entra en bucle de reinicios y systemd lo bloquea
    # ("start of the service was attempted too often").
    mkdir -p "$SHELL_DIR/scripts"
    install -m755 "$REPO/scripts/caparazon-shell" "$SHELL_DIR/scripts/caparazon-shell"
}

install_bridge() {
    echo "Instalando el puente de escritorios"
    mkdir -p "$BIN_DIR" "$WM_LIB_DIR" "$KWIN_DIR"
    install -m755 "$REPO/integration/bin/ezku-desktops-bootstrap.sh" "$BIN_DIR/"
    install -m755 "$REPO/integration/bin/ezku-desktops-daemon.py" "$BIN_DIR/"
    install -m755 "$REPO/integration/bin/caparazon-guardian.sh" "$BIN_DIR/"
    # Primero el modulo: el lanzador no puede quedar sin el. El bytecode de la
    # version anterior se quita; Python lo rehace en la primera llamada.
    install -m644 "$REPO/integration/bin/caparazon_wm.py" "$WM_LIB_DIR/"
    rm -rf "$WM_LIB_DIR/__pycache__"
    install -m755 "$REPO/integration/bin/caparazon-wm.py" "$BIN_DIR/caparazon-wm"
    install -m755 "$REPO/integration/bin/caparazon-shell-ipc.sh" "$BIN_DIR/caparazon-shell-ipc"
    install -m755 "$REPO/integration/bin/caparazon-shell-path.sh" "$BIN_DIR/caparazon-shell-path"
    install -m755 "$REPO/integration/bin/niri-solo-maximize" "$BIN_DIR/"
    install -m644 \
        "$REPO/integration/kwin/ezkudesktops/contents/code/main.js" \
        "$KWIN_DIR/main.js"
}

install_app_theme_assets() {
    mkdir -p "$APP_THEME_CONFIG_DIR/templates" "$APP_THEME_CONFIG_DIR/templates.d"
    cp -Rf "$APP_THEME_SOURCE_DIR/templates/." "$APP_THEME_CONFIG_DIR/templates/"
    cp -Rf "$APP_THEME_SOURCE_DIR/templates.d/." "$APP_THEME_CONFIG_DIR/templates.d/"
}

install_niri_config() {
    # Sólo si no hay config de niri: nunca pisar ~/.config/niri/config.kdl.
    local source="$REPO/integration/niri/config.kdl"
    local target="$CONFIG_HOME/niri/config.kdl"
    if [ ! -f "$source" ]; then
        return 0
    fi
    if [ -e "$target" ] || [ -L "$target" ]; then
        echo "AVISO: $target ya existe; no se sobreescribe."
        echo "       Diff con el dotfile del repo:"
        echo "       diff -u ${target@Q} ${source@Q}"
        return 0
    fi
    # En Plasma sin niri el dotfile no pinta nada: ni se ofrece.
    if is_kde_session && ! command -v niri >/dev/null 2>&1; then
        return 0
    fi
    if ! command -v niri >/dev/null 2>&1; then
        echo "AVISO: no se detecto niri en el PATH; el dotfile queda listo por si lo instalas."
    fi
    if ! confirm "Copiar el dotfile de niri a $target?"; then
        echo "       Se omite el dotfile de niri. Copialo a mano con:"
        echo "       install -Dm644 ${source@Q} ${target@Q}"
        return 0
    fi
    echo "Instalando el dotfile de niri en $target"
    mkdir -p "$(dirname "$target")"
    install -m644 "$source" "$target"
    # El config incluye config.d/: el borde lo publica accent-theme ahí.
    local snippets="$REPO/integration/niri/config.d"
    if [ -d "$snippets" ]; then
        mkdir -p "$CONFIG_HOME/niri/config.d"
        install -m644 "$snippets"/*.kdl "$CONFIG_HOME/niri/config.d/"
    fi
    if command -v niri >/dev/null 2>&1; then
        niri validate -c "$target"
    fi
}

# Elige el tema de iconos que debe usar la shell en niri.
#
# Si el config ya fija un tema y ese tema está instalado, se respeta (aunque
# viva en un snippet incluido). Si no, se prueba el tema de KDE, luego
# Papirus-Dark y luego los temas habituales: el primero instalado gana. Así el
# instalador nunca deja la shell con un tema inexistente (p. ej. Reversal-dark)
# y, cuando hay KDE, la shell sigue el mismo tema que el escritorio.
resolve_niri_icon_theme() {
    local state="$1"
    local kde_theme="${2:-}"
    python3 - "$state" "$kde_theme" <<'PY'
import json
import sys

try:
    state = json.loads(sys.argv[1])
except json.JSONDecodeError:
    raise SystemExit(0) from None
kde_theme = sys.argv[2].strip()
themes = set(state.get("themes", []))
current = state.get("current", "")
if state.get("configured") and current in themes:
    raise SystemExit(0)
for candidate in (kde_theme, "Papirus-Dark", "Tela-circle-dark", "Adwaita", "breeze"):
    if candidate and candidate in themes:
        print(candidate)
        raise SystemExit(0)
if themes:
    print(sorted(themes)[0])
PY
}

install_niri_icon_theme() {
    # El tema de iconos lo fija el config de niri. En Plasma lo pone KDE y no
    # se toca nada: aquí sólo es para niri, donde nadie lo configura y la shell
    # se quedaría sin iconos. Si el config ya trae un tema que no existe (p. ej.
    # un dotfile viejo con Reversal-dark), se sustituye por uno instalado.
    if is_kde_session; then
        return 0
    fi
    local target="$CONFIG_HOME/niri/config.kdl"
    if [ ! -f "$target" ]; then
        return 0
    fi
    local cli="$REPO/integration/bin/caparazon-wm.py"
    local state kde_theme chosen
    if ! state="$(python3 -B "$cli" icon-theme 2>/dev/null)"; then
        echo "AVISO: no se pudo leer el tema de iconos de niri."
        return 0
    fi
    kde_theme=""
    if command -v kreadconfig6 >/dev/null 2>&1; then
        kde_theme="$(kreadconfig6 --file kdeglobals --group Icons --key Theme \
            2>/dev/null || true)"
    fi
    chosen="$(resolve_niri_icon_theme "$state" "$kde_theme" 2>/dev/null || true)"
    if [ -z "$chosen" ]; then
        return 0
    fi
    if python3 -B "$cli" icon-theme --set "$chosen" 2>/dev/null; then
        echo "Tema de iconos de niri: $chosen"
    else
        echo "AVISO: no se pudo aplicar el tema de iconos '$chosen'."
    fi
}

update_branch() {
    local dir="$1"
    local branch
    branch="$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
    if [ -n "$branch" ] && [ "$branch" != "HEAD" ]; then
        printf '%s\n' "$branch"
        return 0
    fi
    branch="$(git -C "$REPO" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
    if [ -n "$branch" ] && [ "$branch" != "HEAD" ]; then
        printf '%s\n' "$branch"
        return 0
    fi
    printf 'main\n'
}

install_updater() {
    local shell_path="$1"
    local update_repo=""
    if [ -d "$REPO/.git" ]; then
        update_repo="$REPO"
    fi
    echo "Instalando el actualizador"
    mkdir -p "$BIN_DIR" "$(dirname "$UPDATE_CONF")"
    install -m755 "$REPO/integration/bin/caparazon-update-check.sh" "$BIN_DIR/"
    install -m755 "$REPO/integration/bin/caparazon-update.sh" "$BIN_DIR/"
    printf '{\n  "repo": "%s",\n  "branch": "%s",\n  "shell": "%s"\n}\n' \
        "$update_repo" "$(update_branch "$shell_path")" "$shell_path" \
        > "$UPDATE_CONF"
}

install_scale() {
    # La escala de la interfaz viaja como variable de entorno del servicio.
    # El arranque automático sigue siendo el de siempre (env ... quickshell):
    # si este drop-in falta o el fichero no existe, systemd arranca igual con
    # escala 1, así que nunca puede dejar la shell sin arrancar.
    local dropin_dir="$CONFIG_HOME/systemd/user/caparazon-shell.service.d"
    echo "Preparando la escala de la interfaz"
    mkdir -p "$dropin_dir"
    cat > "$dropin_dir/scale.conf" <<'EOF'
[Service]
EnvironmentFile=-%h/.config/caparazon/scale.env
EOF
    systemctl --user daemon-reload 2>/dev/null || true
}

install_autostart() {
    echo "Registrando el arranque automatico"
    mkdir -p "$AUTOSTART_DIR"
    # El arranque llama a este lanzador: sin permiso de ejecución systemd
    # falla con 203/EXEC y la shell no arranca (pasa si el repo se copió
    # desde un zip o un montaje que pierde los permisos).
    if [ -f "$SHELL_DIR/scripts/caparazon-shell" ]; then
        chmod 755 "$SHELL_DIR/scripts/caparazon-shell"
    fi
    if [ ! -x "$SHELL_DIR/scripts/caparazon-shell" ]; then
        echo "AVISO: falta $SHELL_DIR/scripts/caparazon-shell o no es ejecutable" >&2
    fi
    render "$REPO/integration/autostart/ezku-desktops-bridge.desktop.in" \
        "@HOME@/.local/bin/ezku-desktops-bootstrap.sh" \
        "$(quote_path "$BIN_DIR/ezku-desktops-bootstrap.sh")" \
        > "$AUTOSTART_DIR/ezku-desktops-bridge.desktop"
    render "$REPO/integration/autostart/caparazon-guardian.desktop.in" \
        "@HOME@/.local/bin/caparazon-guardian.sh" \
        "$(quote_path "$BIN_DIR/caparazon-guardian.sh")" \
        > "$AUTOSTART_DIR/caparazon-guardian.desktop"
}

stop_stale_app_units() {
    # systemd convierte cada .desktop de autostart en una unit app-*: un
    # resto del arranque antiguo (por ejemplo un .bak) abriría una segunda
    # shell junto a la del servicio.
    local unit
    while IFS= read -r unit; do
        [ -n "$unit" ] || continue
        systemctl --user disable --now "$unit" >/dev/null 2>&1 || true
    done < <(
        systemctl --user list-units --all --no-legend --plain 'app-caparazon*' \
            2>/dev/null | cut -d' ' -f1
    )
}

install_shell_service() {
    local shell_path="$1"
    echo "Instalando el servicio de la shell"
    local unit_dir="$CONFIG_HOME/systemd/user"
    local unit_path="$unit_dir/caparazon-shell.service"
    mkdir -p "$unit_dir"
    render "$REPO/integration/systemd/caparazon-shell.service.in" \
        "@SHELL_LAUNCHER@" "$(quote_path "$shell_path/scripts/caparazon-shell")" \
        "@BIN_DIR@" "$BIN_DIR" \
        > "$unit_path"
    chmod 644 "$unit_path"
    if is_kde_session; then
        # Su OnFailure: sin Caparazon, vuelven los paneles que se quitaran.
        local backup="${BACKUP_DIR//%/%%}"
        render "$REPO/integration/systemd/caparazon-paneles.service.in" \
            "@BACKUP_EXEC@" "${backup//\$/\$\$}" "@BACKUP@" "$backup" > "$PANELS_UNIT"
        chmod 644 "$PANELS_UNIT"
    fi
    # Si el lanzador no está, el servicio no puede arrancar: se avisa con
    # el remedy, no con un 203/EXEC cinco minutos después.
    if [ ! -x "$shell_path/scripts/caparazon-shell" ]; then
        echo "ERROR: falta $shell_path/scripts/caparazon-shell o no es ejecutable." >&2
        echo "       El servicio no arrancara hasta arreglarlo." >&2
        echo "       Fix: install -m755 $REPO/scripts/caparazon-shell" \
            "$shell_path/scripts/caparazon-shell" >&2
    fi
    # El arranque deja de ser un .desktop de autostart: ahora lo manda
    # systemd, que sobrevive a una actualización del repo.
    stop_stale_app_units
    rm -f "$AUTOSTART_DIR"/caparazon.desktop*
    systemctl --user daemon-reload \
        || echo "AVISO: no se pudo recargar systemd --user" >&2
    systemctl --user disable --now app-caparazon@autostart.service >/dev/null 2>&1 \
        || true
    # Si el servicio fallo muchas veces, systemd lo bloquea ("start request
    # repeated too quickly"): hay que limpiar ese estado antes de arrancarlo.
    systemctl --user reset-failed caparazon-shell.service >/dev/null 2>&1 || true
    systemctl --user enable --now caparazon-shell.service \
        || echo "AVISO: no se pudo habilitar caparazon-shell.service" >&2
}

existing_shell_dir() {
    local unit="$CONFIG_HOME/systemd/user/caparazon-shell.service"
    local autostart="$AUTOSTART_DIR/caparazon.desktop"
    local path
    if [ -f "$unit" ]; then
        path="$(sed -n 's|^ExecStart="\{0,1\}\(.*\)/scripts/caparazon-shell"\{0,1\}$|\1|p' "$unit" | head -n 1)"
        if [ -n "$path" ] && [ -f "$path/shell.qml" ]; then
            printf '%s\n' "$path"
            return 0
        fi
    fi
    [ -f "$autostart" ] || return 1
    path="$(sed -n -e 's/.*quickshell -p "\([^"]*\)".*/\1/p' \
        -e 's/.*quickshell -p \([^" ][^ ]*\).*/\1/p' "$autostart" | head -n 1)"
    # Arranque con el lanzador (aplica la escala): sale la ruta del script.
    if [ -z "$path" ]; then
        path="$(sed -n 's|^Exec="\{0,1\}\(.*\)/scripts/caparazon-shell"\{0,1\}$|\1|p' "$autostart" | head -n 1)"
    fi
    [ -n "$path" ] || return 1
    [ -f "$path/shell.qml" ] || return 1
    printf '%s\n' "$path"
}

install_shortcut() {
    local shell_path="$1"
    local applications="$DATA_HOME/applications"
    local desktop="$applications/$MENU_SHORTCUT_ID.desktop"
    echo "Instalando el atajo global del menu"
    mkdir -p "$applications"
    render "$REPO/integration/shortcuts/caparazon-menu.desktop.in" \
        "@SHELL_PATH@" "$(quote_path "$shell_path")" \
        > "$desktop"
    chmod 644 "$desktop"
    if is_kde_session; then
        bind_shortcut_key
        refresh_service_cache
    else
        echo "       En niri los atajos los aporta el bloque binds de ~/.config/niri/config.kdl"
    fi
}

refresh_service_cache() {
    local builder
    for builder in kbuildsycoca6 kbuildsycoca5; do
        if command -v "$builder" >/dev/null 2>&1; then
            suelto "$builder" --noincremental >/dev/null 2>&1 || true
            return 0
        fi
    done
}

refresh_shortcut_hint() {
    if pgrep -x kwin_wayland >/dev/null 2>&1; then
        echo "       El atajo global se activa al reiniciar el compositor"
        echo "       (o al cerrar y abrir la sesion)."
    fi
}

bind_shortcut_key() {
    # El atajo global de KDE solo aplica a Plasma; en niri manda el binds.
    # Escribe _launch=Meta en nuestra seccion y se lo quita al lanzador de
    # Plasma, que lo recupera al desinstalar.
    if ! is_kde_session; then
        return 0
    fi
    atajos aplicar
}

# Un checkout del motor que ya estaba antes que Caparazon no se actualiza, y
# uno enlazado tampoco: git escribiria en el del usuario.
engine_is_ours() {
    [ ! -L "$ACCENT_THEME_SOURCE" ] || return 1
    [ ! -e "$ACCENT_THEME_SOURCE" ] || respaldo tiene "$ACCENT_THEME_SOURCE"
}

fetch_theme_engine() {
    echo "Obteniendo el motor accent-theme"
    if ! engine_is_ours; then
        echo "       usando el checkout local $ACCENT_THEME_SOURCE"
        return 0
    fi
    if [ ! -e "$ACCENT_THEME_SOURCE" ]; then
        mkdir -p "$(dirname "$ACCENT_THEME_SOURCE")"
        case "$ACCENT_THEME_REPO" in
            http*) suelto git clone --depth 1 "$ACCENT_THEME_REPO" "$ACCENT_THEME_SOURCE" ;;
            *) suelto git clone "$ACCENT_THEME_REPO" "$ACCENT_THEME_SOURCE" ;;
        esac
    elif [ -z "$ACCENT_THEME_REF" ] && [ -d "$ACCENT_THEME_SOURCE/.git" ]; then
        pull_if_tracking "$ACCENT_THEME_SOURCE"
    fi
    if [ -n "$ACCENT_THEME_REF" ] && [ "$(engine_commit)" != "$ACCENT_THEME_REF" ]; then
        suelto git -C "$ACCENT_THEME_SOURCE" fetch --depth 1 "$ACCENT_THEME_REPO" "$ACCENT_THEME_REF"
        suelto git -C "$ACCENT_THEME_SOURCE" checkout --quiet --detach "$ACCENT_THEME_REF"
    fi
}

engine_commit() {
    git -C "$ACCENT_THEME_SOURCE" rev-parse HEAD 2>/dev/null || true
}

# Trae el motor y comprueba que la capa de Caparazon sabe acotarlo. Va antes
# que cualquier otro cambio: si el motor no vale, no se instala nada.
prepare_theme_engine() {
    is_kde_session || return 0
    local previous=""
    if engine_is_ours; then
        previous="$(engine_commit)"
    fi
    fetch_theme_engine
    if python3 -I -B "$ACCENT_LAYER" --motor "$ACCENT_THEME_SOURCE" \
        --alcance caparazon --comprobar; then
        return 0
    fi
    if [ -n "$previous" ] && [ "$(engine_commit)" != "$previous" ]; then
        echo "       Se vuelve a la version anterior del motor." >&2
        git -C "$ACCENT_THEME_SOURCE" checkout --quiet --detach "$previous"
    fi
    return 1
}

read_install_conf() {
    sed -n "s/^$1=//p" "$INSTALL_CONF" 2>/dev/null | head -n 1 || true
}

# Hasta donde llega el tema: lo pedido ahora, lo elegido antes o lo minimo.
theme_scope() {
    local scope="${THEME_SCOPE_REQUEST:-$(read_install_conf alcance)}"
    if [ "$scope" = "apps" ]; then
        printf 'apps\n'
    else
        printf 'caparazon\n'
    fi
}

# Los paneles de Plasma: lo pedido ahora, lo elegido antes o quitarlos.
panel_choice() {
    if [ "${PANEL_REQUEST:-$(read_install_conf panel)}" = "con" ]; then
        printf 'con\n'
    else
        printf 'sin\n'
    fi
}

app_template_names() {
    sed -n "s/^$1 //p" "$APP_THEME_PATHS"
}

# El instalador del motor registra todas las aplicaciones; aqui se instala solo
# lo necesario: un envoltorio, la capa que lo limita y su servicio.
install_theme_engine() {
    local scope panel
    scope="$(theme_scope)"
    panel="$(panel_choice)"
    echo "Instalando el motor accent-theme (alcance: $scope)"
    mkdir -p "$BIN_DIR" "$ACCENT_LAYER_DIR" "$SYSTEMD_USER_DIR" "$(dirname "$INSTALL_CONF")"
    install -m644 "$ACCENT_LAYER" "$INSTALL_LIB/respaldo.py" "$APP_THEME_PATHS" \
        "$ACCENT_LAYER_DIR/"
    printf 'alcance=%s\nmatugen=%s\npanel=%s\n' "$scope" "$MATUGEN_BIN" "$panel" \
        > "$INSTALL_CONF"
    # Se borra antes: si fuera un enlace, se escribiria en su destino.
    rm -f "$ACCENT_THEME_BIN"
    cat > "$ACCENT_THEME_BIN" <<WRAPPER
#!/bin/bash
# Generado por el install.sh de Caparazon; no editar a mano.
export MATUGEN=$(printf '%q' "$MATUGEN_BIN")
exec python3 -I -B $(printf '%q' "$ACCENT_LAYER_DIR/accent_caparazon.py") \\
    --motor $(printf '%q' "$ACCENT_THEME_SOURCE") --alcance $scope \\
    --envoltorio $(printf '%q' "$ACCENT_THEME_BIN") \\
    --respaldo $(printf '%q' "$BACKUP_DIR") \\
    --tabla $(printf '%q' "$ACCENT_LAYER_DIR/rutas-apps.txt") -- "\$@"
WRAPPER
    chmod 755 "$ACCENT_THEME_BIN"
    render "$REPO/integration/systemd/accent-theme.service.in" \
        "@BIN_DIR@/accent-theme" "$(quote_path "$ACCENT_THEME_BIN")" \
        "@BIN_DIR@" "$BIN_DIR" "@MATUGEN@" "$MATUGEN_BIN" > "$ACCENT_THEME_UNIT"
    chmod 644 "$ACCENT_THEME_UNIT"
}

start_theme_service() {
    systemctl --user daemon-reload \
        || echo "AVISO: no se pudo recargar systemd --user" >&2
    systemctl --user enable accent-theme.service >/dev/null 2>&1 \
        || echo "AVISO: no se pudo habilitar accent-theme.service" >&2
    # restart y no start: al actualizar, el vigilante debe cargar la capa nueva.
    systemctl --user restart accent-theme.service \
        || echo "AVISO: no se pudo arrancar accent-theme.service" >&2
}

# Plantillas de otras aplicaciones: solo con --tema-apps.
register_app_templates() {
    local app staging
    [ "$(theme_scope)" = "apps" ] || return 0
    echo "Registrando las plantillas de otras aplicaciones"
    while read -r app; do
        if [ ! -f "$ACCENT_THEME_SOURCE/templates.d/$app.toml" ]; then
            echo "AVISO: el motor no trae la plantilla de $app; se omite" >&2
            continue
        fi
        # register busca la plantilla junto a su descriptor.
        staging="$(mktemp -d)"
        cp -R "$ACCENT_THEME_SOURCE/templates/$app/." "$staging/"
        cp "$ACCENT_THEME_SOURCE/templates.d/$app.toml" "$staging/"
        suelto "$ACCENT_THEME_BIN" register --app "$app" --descriptor "$staging/$app.toml"
        rm -rf "$staging"
    done < <(app_template_names plantilla)
    while read -r app; do
        [ -d "$ACCENT_THEME_SOURCE/templates/$app" ] || continue
        mkdir -p "$CONFIG_HOME/accent-theme/templates/$app"
        cp -R "$ACCENT_THEME_SOURCE/templates/$app/." \
            "$CONFIG_HOME/accent-theme/templates/$app/"
    done < <(app_template_names nativa)
}

# Al volver de --tema-apps al tema minimo, cada archivo recupera su original.
leave_app_theme() {
    if [ "$(theme_scope)" = "caparazon" ] && [ "$PREVIOUS_SCOPE" = "apps" ]; then
        echo "Devolviendo los colores de otras aplicaciones"
        respaldo restaurar --solo-apps
    fi
}

register_caparazon_theme() {
    echo "Registrando las plantillas de Caparazon"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell \
        --descriptor "$ACCENT_THEME_DESCRIPTOR"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-oled \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_OLED"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-perla \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_PERLA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-ghost \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_GHOST"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-mamba-negra \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_MAMBA_NEGRA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-liquid-glass \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_LIQUID_GLASS"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-comic \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_COMIC"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-vidrio-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_VIDRIO_MAMBA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-tinta-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_TINTA_MAMBA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-cristal-anime \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_CRISTAL_ANIME"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-mamba-anime \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_MAMBA_ANIME"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-pixel \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_PIXEL"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-pixel-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_PIXEL_MAMBA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-neon \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_NEON"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-acuarela \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_ACUARELA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-acuarela-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_ACUARELA_MAMBA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-crt \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_CRT"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-tela \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_TELA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-tela-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_TELA_MAMBA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-nebula \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_NEBULA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-nebula-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_NEBULA_MAMBA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-nevada \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_NEVADA"
    suelto "$ACCENT_THEME_BIN" register --app caparazon-shell-nevada-mamba \
        --descriptor "$ACCENT_THEME_DESCRIPTOR_NEVADA_MAMBA"
    register_app_templates
    suelto "$ACCENT_THEME_BIN" generate
}

link_xdg_cache() {
    if [ "$CACHE_HOME" = "$HOME/.cache" ]; then
        return 0
    fi
    mkdir -p "$CACHE_HOME" "$HOME/.cache/caparazon"
    if [ -L "$CACHE_HOME/caparazon" ]; then
        rm -f "$CACHE_HOME/caparazon"
    elif [ -e "$CACHE_HOME/caparazon" ]; then
        echo "AVISO: $CACHE_HOME/caparazon ya existe y no es un enlace." >&2
        echo "       Enlaza a mano si lo quieres usar: $HOME/.cache/caparazon" >&2
        return 0
    fi
    ln -s "$HOME/.cache/caparazon" "$CACHE_HOME/caparazon"
}

# Lo ultimo: hasta que Caparazon no aguanta en marcha, la unica barra es la de
# Plasma. Un fallo no estropea la instalacion: los paneles se quedan.
apply_panel_choice() {
    is_kde_session || return 0
    if [ "$(panel_choice)" = "con" ]; then
        paneles hay || return 0
        echo "Devolviendo los paneles de Plasma"
        paneles devolver \
            || echo "AVISO: no se pudieron devolver. Repite ./install.sh --con-panel-plasma" >&2
        return 0
    fi
    paneles hay \
        || echo "Quitando los paneles de Plasma (el escritorio parpadea un momento)"
    paneles quitar \
        || echo "AVISO: los paneles de Plasma se quedan puestos. Repite ./install.sh para reintentarlo." >&2
}

# --con-panel-plasma sin instalar.
return_panels() {
    if paneles hay; then
        echo "Devolviendo los paneles de Plasma (el escritorio parpadea un momento)"
        paneles devolver
    else
        # Apunta tambien que ya no se quieren quitar.
        paneles devolver
        echo "No hay paneles de Plasma guardados: no se quitaron o ya se devolvieron."
    fi
}

validate_one_palette() {
    local palette="$1"
    local missing_tokens=""
    local token
    if [ ! -f "$palette" ]; then
        echo "ERROR: el motor no genero $palette" >&2
        return 1
    fi
    while read -r token || [ -n "$token" ]; do
        [ -z "$token" ] && continue
        if ! grep -q "\"$token\"" "$palette"; then
            missing_tokens="$missing_tokens $token"
        fi
    done < "$ACCENT_THEME_TOKENS"
    if [ -n "$missing_tokens" ]; then
        echo "ERROR: la paleta $palette no contiene:$missing_tokens" >&2
        return 1
    fi
    echo "Paleta validada en $palette"
}

validate_palette() {
    local palette
    for palette in "${ACCENT_THEME_PALETTES[@]}"; do
        validate_one_palette "$palette"
    done
}

install_theme() {
    install_app_theme_assets
    if ! is_kde_session; then
        echo "El motor accent-theme es exclusivo de KDE/Plasma: se omite."
        echo "       La shell usara su paleta Material por defecto (matugen no hace falta)."
        if ! command -v powerprofilesctl >/dev/null 2>&1; then
            echo "AVISO: el selector de perfil energético necesita power-profiles-daemon."
            echo "       $(install_hint power-profiles-daemon)"
        fi
        if ! package_installed papirus-icon-theme; then
            echo "AVISO: en niri la shell necesita el tema de iconos Papirus."
            echo "       $(install_hint papirus-icon-theme)"
        fi
        require_niri_runtime_dependencies
        return 0
    fi
    echo "Conectando el tema accent-theme"
    install_theme_engine
    leave_app_theme
    register_caparazon_theme
    start_theme_service
    link_xdg_cache
    validate_palette
}

# --- Que se toca -------------------------------------------------------------
# Unica lista de rutas: de aqui salen el respaldo, la simulacion y lo que
# devuelve `desinstalar`. Las clases se explican en integration/install/respaldo.py.

target() {
    local class="$1" path
    shift
    for path in "$@"; do
        printf '%s\t%s\n' "$class" "$path"
    done
}

list_targets() {
    local app file
    if [ "$ACTIVE_SHELL_DIR" = "$SHELL_DIR" ]; then
        target propio "$SHELL_DIR" \
            "$AUTOSTART_DIR/ezku-desktops-bridge.desktop" \
            "$AUTOSTART_DIR/caparazon-guardian.desktop"
    fi
    if [ "$ACTIVE_SHELL_DIR" != "$SHELL_DIR" ]; then
        # La shell de otro sitio no es nuestra: solo se asegura su lanzador.
        file="$ACTIVE_SHELL_DIR/scripts/caparazon-shell"
        if [ -e "$file" ]; then target modo "$file"; else target propio "$file"; fi
    fi
    for file in "$AUTOSTART_DIR"/caparazon.desktop*; do
        if [ -e "$file" ] || [ -L "$file" ]; then target propio "$file"; fi
    done
    target propio "$SYSTEMD_USER_DIR/caparazon-shell.service" \
        "$SYSTEMD_USER_DIR/caparazon-shell.service.d/scale.conf" \
        "$SYSTEMD_USER_DIR/default.target.wants/caparazon-shell.service" \
        "$DATA_HOME/applications/$MENU_SHORTCUT_ID.desktop" \
        "$BIN_DIR/ezku-desktops-bootstrap.sh" \
        "$BIN_DIR/ezku-desktops-daemon.py" \
        "$BIN_DIR/caparazon-guardian.sh" \
        "$BIN_DIR/caparazon-wm" "$WM_LIB_DIR" \
        "$BIN_DIR/caparazon-shell-ipc" \
        "$BIN_DIR/caparazon-shell-path" \
        "$BIN_DIR/niri-solo-maximize" \
        "$BIN_DIR/caparazon-update-check.sh" \
        "$BIN_DIR/caparazon-update.sh" \
        "$HOME/.local/share/kwin/scripts/ezkudesktops" \
        "$UPDATE_CONF" "$APP_THEME_CONFIG_DIR"
    # Cache de la shell: paletas, clima, letras y el historial del portapapeles,
    # que guarda en claro lo ultimo que se copio.
    target cache "$HOME/.cache/caparazon" "$HOME/.cache/ezku-desktops.json" \
        "$HOME/.cache/ezku-desktops.json.tmp"
    if [ "$CACHE_HOME" != "$HOME/.cache" ] \
        && { [ ! -e "$CACHE_HOME/caparazon" ] || [ -L "$CACHE_HOME/caparazon" ]; }; then
        target cache "$CACHE_HOME/caparazon"
    fi
    # Registro del puente de escritorios, con titulos de ventana.
    if [ ! -e "$BRIDGE_LOG" ]; then
        target cache "$BRIDGE_LOG"
    fi
    target datos "$CONFIG_HOME/caparazon" "$HOME/.config/caparazon-shell"
    # Antes que el tema: si se copia el dotfile de niri, su borde es parte de el.
    list_niri_targets
    # La shell los cambia en marcha: temas de iconos y cursor, luz nocturna.
    target copia "$CONFIG_HOME/gtk-3.0/settings.ini" \
        "$CONFIG_HOME/gtk-4.0/settings.ini"
    if is_kde_session; then
        target copia "$CONFIG_HOME/kwinrc"
        target atajos "$SHORTCUTS_FILE"
        list_theme_targets
    fi
}

list_theme_targets() {
    local app
    # Un enlace o un checkout que no puso el instalador se usan sin tocarlos.
    if engine_is_ours || { previous_install && [ ! -L "$ACCENT_THEME_SOURCE" ]; }; then
        target motor "$ACCENT_THEME_SOURCE"
    fi
    target propio "$ACCENT_THEME_BIN" "$ACCENT_THEME_UNIT" "$PANELS_UNIT" \
        "$SYSTEMD_USER_DIR/default.target.wants/accent-theme.service" \
        "$ACCENT_LAYER_DIR" "$INSTALL_CONF" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_OLED" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_PERLA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_GHOST" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_MAMBA_NEGRA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_LIQUID_GLASS" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_COMIC" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_VIDRIO_MAMBA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_TINTA_MAMBA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_CRISTAL_ANIME" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_MAMBA_ANIME" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_PIXEL" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_PIXEL_MAMBA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_NEON" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_ACUARELA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_ACUARELA_MAMBA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_CRT" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_TELA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_TELA_MAMBA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_NEBULA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_NEBULA_MAMBA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_NEVADA" \
        "$ACCENT_THEME_INSTALLED_DESCRIPTOR_NEVADA_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR" \
        "$ACCENT_THEME_TEMPLATE_DIR_OLED" \
        "$ACCENT_THEME_TEMPLATE_DIR_PERLA" \
        "$ACCENT_THEME_TEMPLATE_DIR_GHOST" \
        "$ACCENT_THEME_TEMPLATE_DIR_MAMBA_NEGRA" \
        "$ACCENT_THEME_TEMPLATE_DIR_LIQUID_GLASS" \
        "$ACCENT_THEME_TEMPLATE_DIR_COMIC" \
        "$ACCENT_THEME_TEMPLATE_DIR_VIDRIO_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR_TINTA_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR_CRISTAL_ANIME" \
        "$ACCENT_THEME_TEMPLATE_DIR_MAMBA_ANIME" \
        "$ACCENT_THEME_TEMPLATE_DIR_PIXEL" \
        "$ACCENT_THEME_TEMPLATE_DIR_PIXEL_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR_NEON" \
        "$ACCENT_THEME_TEMPLATE_DIR_ACUARELA" \
        "$ACCENT_THEME_TEMPLATE_DIR_ACUARELA_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR_CRT" \
        "$ACCENT_THEME_TEMPLATE_DIR_TELA" \
        "$ACCENT_THEME_TEMPLATE_DIR_TELA_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR_NEBULA" \
        "$ACCENT_THEME_TEMPLATE_DIR_NEBULA_MAMBA" \
        "$ACCENT_THEME_TEMPLATE_DIR_NEVADA" \
        "$ACCENT_THEME_TEMPLATE_DIR_NEVADA_MAMBA"
    target cache "$CONFIG_HOME/accent-theme/matugen.toml" "$CACHE_HOME/accent-theme"
    # Las instalaciones antiguas registraban siempre todas las aplicaciones.
    if [ "$(theme_scope)" = "apps" ] || previous_install; then
        while read -r app; do
            target propio "$CONFIG_HOME/accent-theme/templates.d/$app.toml" \
                "$CONFIG_HOME/accent-theme/templates/$app"
        done < <(app_template_names plantilla; app_template_names nativa)
    fi
    if [ "$(theme_scope)" = "apps" ]; then
        respaldo tabla "$APP_THEME_PATHS"
    fi
}

list_niri_targets() {
    local file
    if [ -e "$CONFIG_HOME/niri/config.kdl" ] || [ -L "$CONFIG_HOME/niri/config.kdl" ]; then
        # En niri puede cambiar el tema de iconos, en el config o un snippet.
        is_kde_session && return 0
        while IFS= read -r file; do
            target usuario "$file"
        done < <(find "$CONFIG_HOME/niri" -name '*.kdl' | sort)
        return 0
    fi
    if is_kde_session && ! command -v niri >/dev/null 2>&1; then
        return 0
    fi
    target usuario "$CONFIG_HOME/niri/config.kdl"
    for file in "$REPO"/integration/niri/config.d/*.kdl; do
        target usuario "$CONFIG_HOME/niri/config.d/$(basename "$file")"
    done
}

# Habia ya un Caparazon instalado por una version sin respaldo. No se puede
# saber que archivos eran suyos, asi que se tratan como los demas: se copian y
# desinstalar vuelve a ese estado.
previous_install() {
    [ "$(respaldo estado)" = "ninguno" ] || return 1
    [ -f "$UPDATE_CONF" ] || [ -n "$EXISTING_SHELL_DIR" ]
}

backup_originals() {
    local targets unit
    echo "Guardando los originales en $BACKUP_DIR"
    if previous_install; then
        echo "       Ya habia un Caparazon sin respaldo: desinstalar volvera a el."
    fi
    # Aparte y no en una tuberia: la lista depende de si ya hay respaldo.
    targets="$(list_targets)"
    printf '%s\n' "$targets" | respaldo guardar
    [ "$(respaldo estado)" = "preparado" ] || return 0
    for unit in caparazon-shell.service accent-theme.service; do
        [ -e "$SYSTEMD_USER_DIR/$unit" ] || continue
        respaldo servicio "$unit" \
            "$(systemctl --user is-enabled "$unit" 2>/dev/null || true)" \
            "$(systemctl --user is-active "$unit" 2>/dev/null || true)"
    done
}

simulate_install() {
    echo "Simulacion: esto es lo que cambiaria. No se escribe nada."
    echo
    echo "Archivos:"
    list_targets | respaldo plan
    echo "  respaldo   $BACKUP_DIR"
    if [ "$ACTIVE_SHELL_DIR" = "$SHELL_DIR" ] \
        && git -C "$REPO" rev-parse --verify --quiet '@{upstream}' >/dev/null 2>&1; then
        echo "  git pull   $REPO"
    fi
    echo "Servicios de usuario:"
    echo "  habilitar y arrancar  caparazon-shell.service"
    if is_kde_session; then
        echo "  habilitar y arrancar  accent-theme.service (alcance: $(theme_scope))"
    fi
    echo "  deshabilitar          app-caparazon*.service (arranque antiguo), si hay"
    if is_kde_session; then
        echo "Atajos:"
        atajos aplicar --simular
        echo "  cache      KDE regenera su indice de aplicaciones (~/.cache/ksycoca6_*)"
        echo "Descargas:"
        if engine_is_ours; then
            echo "  $ACCENT_THEME_REPO ${ACCENT_THEME_REF:+($ACCENT_THEME_REF)}"
        else
            echo "  ninguna (se usa $ACCENT_THEME_SOURCE)"
        fi
    fi
    if is_kde_session && [ "$(panel_choice)" = "sin" ]; then
        echo "Paneles de Plasma (reinicia plasmashell, con Caparazon ya en marcha):"
        paneles quitar --simular
    elif is_kde_session && paneles hay; then
        echo "Paneles de Plasma:"
        paneles devolver --simular
    fi
    if [ "$PREFLIGHT_PROBLEMS" -gt 0 ]; then
        echo
        echo "La instalacion real se detendria sin cambiar nada: ver los errores de arriba."
    fi
}

# --- Desinstalar -------------------------------------------------------------

OWN_PROCESSES=("$BIN_DIR/caparazon-guardian.sh" "$BIN_DIR/ezku-desktops-daemon.py")

unload_kwin_script() {
    local method="org.kde.kwin.Scripting.unloadScript" tool
    # Sin sesion no hay KWin, y gdbus intentaria arrancar un bus propio.
    if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] \
        && [ ! -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]; then
        return 0
    fi
    if command -v gdbus >/dev/null 2>&1; then
        suelto gdbus call --session --timeout 5 --dest org.kde.KWin \
            --object-path /Scripting --method "$method" ezkudesktops \
            >/dev/null 2>&1 || true
        return 0
    fi
    for tool in qdbus6 qdbus-qt6; do
        if command -v "$tool" >/dev/null 2>&1; then
            "$tool" --session org.kde.KWin /Scripting "$method" ezkudesktops \
                >/dev/null 2>&1 || true
            return 0
        fi
    done
}

# Vuelve a dejar los servicios que ya existian como estaban.
restore_services() {
    local unit enabled active
    systemctl --user daemon-reload >/dev/null 2>&1 || true
    while read -r unit enabled active; do
        [ -n "$unit" ] || continue
        if [ "$enabled" = "enabled" ]; then
            systemctl --user enable "$unit" >/dev/null 2>&1 || true
        fi
        if [ "$active" = "active" ]; then
            systemctl --user restart "$unit" >/dev/null 2>&1 \
                || echo "AVISO: no se pudo arrancar $unit" >&2
        fi
    done <<< "$1"
}

# Lo que se hace con systemd, KWin y KDE: se anuncia siempre y se ejecuta salvo
# al simular, para que la simulacion no pueda decir otra cosa.
undo_step() {
    printf '  %-10s %s\n' "$1" "$2"
    shift 2
    [ "$SIMULATE" -eq 1 ] || "$@" >/dev/null 2>&1 || true
}

# Que se note que avanza: algun paso puede tardar varios segundos. Si ya no hay
# terminal que lo lea, se sigue en silencio.
announce() {
    echo "$1" 2>/dev/null || exec >/dev/null
}

stop_installed() {
    local script unit scripts=() options=()
    [ "$SIMULATE" -eq 0 ] || options=(--simular)
    # El guardian va primero: relanzaria la shell al verla caer.
    for script in "${OWN_PROCESSES[@]}"; do
        if respaldo tiene "$script"; then scripts+=("$script"); fi
    done
    python3 -B "$INSTALL_LIB/procesos.py" "${options[@]}" "${scripts[@]}" \
        || UNDO_FAILED+=("parar los procesos")
    undo_step descargar "script de KWin ezkudesktops" unload_kwin_script
    for unit in caparazon-shell.service accent-theme.service; do
        if respaldo tiene "$SYSTEMD_USER_DIR/$unit"; then
            undo_step deshabilitar "$unit" systemctl --user disable --now "$unit"
        fi
    done
}

# Deshace lo que apunta el respaldo y nada mas. Cada paso es independiente: si
# alguno falla se siguen los demas, y el respaldo se queda para poder repetir.
UNDO_FAILED=()
uninstall() {
    local state services options=() panels=0
    # A medias seria peor que tardar un poco mas en obedecer un Ctrl+C.
    trap '' INT TERM HUP PIPE
    UNDO_FAILED=()
    [ "$SIMULATE" -eq 0 ] || options=(--simular)
    if ! state="$(respaldo estado)" || ! services="$(respaldo servicios)"; then
        return 1
    fi
    if [ "$state" = "ninguno" ]; then
        respaldo pendientes
        return 0
    fi
    # Los paneles de Plasma, antes de parar Caparazon: siempre hay una barra.
    if paneles hay; then
        panels=1
        announce "Devolviendo los paneles de Plasma..."
        if ! paneles devolver --sin-recordar "${options[@]}"; then
            echo "ERROR: no se desinstala nada mas, para no dejarte sin barra." >&2
            echo "       Arregla la causa y repite: ./install.sh desinstalar" >&2
            echo "       Si no te importa perderlos, dalos por devueltos y repite:" >&2
            echo "       python3 -B ${INSTALL_LIB@Q}/paneles.py olvidar --carpeta ${BACKUP_DIR@Q}" >&2
            return 1
        fi
    fi
    # En "preparado" solo habia copias: servicios y atajos siguen sin tocar.
    if [ "$state" != "preparado" ]; then
        announce "Parando los procesos y servicios..."
        stop_installed
        announce "Devolviendo los atajos..."
        atajos restaurar "${options[@]}" || UNDO_FAILED+=("devolver los atajos")
    fi
    announce "Devolviendo los archivos..."
    respaldo restaurar "${options[@]}" "${PURGE_OPTIONS[@]}" \
        || UNDO_FAILED+=("devolver los archivos")
    [ "$SIMULATE" -eq 0 ] || return 0
    if [ "$state" != "preparado" ]; then
        announce "Avisando a systemd y al escritorio..."
        restore_services "$services"
        [ "$panels" -eq 0 ] || paneles avisos || true
        if is_kde_session; then
            refresh_service_cache
        fi
    fi
    if [ "${#UNDO_FAILED[@]}" -eq 0 ]; then
        announce "Limpiando el respaldo..."
        respaldo cerrar || UNDO_FAILED+=("cerrar el respaldo")
    fi
    [ "${#UNDO_FAILED[@]}" -gt 0 ] || return 0
    echo "ERROR: no se pudo completar todo. Ha fallado:" >&2
    printf '       - %s\n' "${UNDO_FAILED[@]}" >&2
    echo "       Los originales siguen en $BACKUP_DIR" >&2
    echo "       Arregla la causa y repite: ./install.sh desinstalar" >&2
    return 1
}

# Sin respaldo no se sabe que puso el instalador y que es del usuario.
report_without_backup() {
    local found
    echo "No hay respaldo en $BACKUP_DIR: no se quita nada."
    EXISTING_SHELL_DIR="$(existing_shell_dir || true)"
    ACTIVE_SHELL_DIR="${EXISTING_SHELL_DIR:-$SHELL_DIR}"
    found="$(list_targets | respaldo restos)"
    [ -n "$found" ] || return 0
    echo "Podrian ser restos de un instalador antiguo de Caparazon, o tuyos."
    echo "Revisalos y borra a mano los que sobren:"
    printf '%s\n' "$found"
    if [ -f "$SHORTCUTS_FILE" ] && \
        grep -qsF "[services][$MENU_SHORTCUT_ID.desktop]" "$SHORTCUTS_FILE"; then
        echo "El menu de Caparazon tiene aun un atajo global: cambialo en las"
        echo "Preferencias del sistema de KDE si Meta ya no abre el lanzador."
    fi
}

report_leftovers() {
    local path found=0
    for path in "$CONFIG_HOME/caparazon" "$HOME/.config/caparazon-shell" \
        "$HOME/.cache/caparazon" "$CONFIG_HOME/niri/config.kdl" \
        "$PRIVATE_MATUGEN" "$DATA_HOME/accent-theme"; do
        [ -e "$path" ] || continue
        if [ "$found" -eq 0 ]; then
            echo "Se conserva:"
            found=1
        fi
        echo "  $path"
    done
    if pgrep -f "quickshell -p $SHELL_DIR" >/dev/null 2>&1; then
        echo "El proceso de Quickshell sigue vivo: cierralo con"
        echo "  pkill -f 'quickshell -p $SHELL_DIR'"
    fi
    echo "Reinicia la sesion para que Plasma recupere las notificaciones."
    echo "El dotfile de niri no se toca: es tuyo y puedes editarlo a mano."
}

# Un fallo no puede dejar el sistema a medias: la primera instalacion se
# deshace entera y una actualizacion avisa de como volver atras.
STAGE=""
FIRST_INSTALL=0
on_exit() {
    local status=$? output
    trap '' INT TERM HUP PIPE
    trap - EXIT
    [ "$status" -ne 0 ] || return 0
    set +e
    case "$STAGE:$FIRST_INSTALL" in
        preparar:1)
            if uninstall >/dev/null; then
                echo "No se ha cambiado nada." >&2
            fi
            ;;
        preparar:0)
            echo "Se mantiene la instalacion anterior." >&2
            ;;
        instalar:1)
            echo "La instalacion no ha terminado: se deshace." >&2
            # Capturada: si ya no hay quien lea la salida, no debe cortarlo.
            if output="$(uninstall 2>&1)"; then
                output="$output"$'\n'"Todo ha vuelto a como estaba."
            fi
            printf '%s\n' "$output" >&2
            ;;
        instalar:0)
            echo "La actualizacion ha quedado a medias. Para terminarla, repite:" >&2
            echo "  ./install.sh" >&2
            echo "o vuelve a como estaba todo antes de Caparazon con:" >&2
            echo "  ./install.sh desinstalar" >&2
            echo "Los originales estan a salvo en $BACKUP_DIR" >&2
            paneles asegurar
            ;;
    esac
    exit "$status"
}
# Sin esto, al morir por una senal la trampa EXIT veria un estado 0. Se ignoran
# las siguientes para que una segunda no corte la vuelta atras.
interrupted() {
    trap '' INT TERM HUP PIPE
    exit "$1"
}
trap on_exit EXIT
trap 'interrupted 129' HUP
trap 'interrupted 130' INT
trap 'interrupted 141' PIPE
trap 'interrupted 143' TERM

COMMAND=""
PANEL_REQUEST=""
ASSUME_YES="${CAPARAZON_ASSUME_YES:-0}"
SIMULATE=0
THEME_SCOPE_REQUEST=""
PREVIOUS_SCOPE="$(read_install_conf alcance)"
PURGE_OPTIONS=()
for argument in "$@"; do
    case "$argument" in
        -y|--yes) ASSUME_YES=1 ;;
        --simular) SIMULATE=1 ;;
        --tema-apps) THEME_SCOPE_REQUEST="apps" ;;
        --solo-caparazon) THEME_SCOPE_REQUEST="caparazon" ;;
        --sin-panel-plasma) PANEL_REQUEST="sin" ;;
        --con-panel-plasma) PANEL_REQUEST="con" ;;
        --purgar) PURGE_OPTIONS=(--purgar) ;;
        instalar|desinstalar) COMMAND="$argument" ;;
        -h|--help|help) COMMAND="help" ;;
        *)
            echo "Opcion desconocida: $argument" >&2
            usage >&2
            exit 1
            ;;
    esac
done

if [ "$SIMULATE" -eq 0 ] && [ "$COMMAND" != "help" ]; then
    take_lock
    PREVIOUS_SCOPE="$(read_install_conf alcance)"
fi

if [ -z "$COMMAND" ]; then
    COMMAND="instalar"
    [ "$PANEL_REQUEST" != "con" ] || COMMAND="devolver-paneles"
fi

case "$COMMAND" in
    devolver-paneles)
        respaldo comprobar
        if [ "$SIMULATE" -eq 1 ]; then
            echo "Simulacion: esto es lo que haria. No se escribe nada."
            paneles devolver --simular
            exit 0
        fi
        return_panels
        ;;
    instalar)
        # Un respaldo danado se explica aqui, antes de tocar nada.
        respaldo comprobar
        EXISTING_SHELL_DIR="$(existing_shell_dir || true)"
        ACTIVE_SHELL_DIR="${EXISTING_SHELL_DIR:-$SHELL_DIR}"
        preflight
        if [ "$SIMULATE" -eq 1 ]; then
            simulate_install
            exit 0
        fi
        if [ "$PREFLIGHT_PROBLEMS" -gt 0 ]; then
            echo "No se ha cambiado nada." >&2
            exit 1
        fi
        if [ "$ACTIVE_SHELL_DIR" = "$SHELL_DIR" ]; then
            update_repository
        fi
        respaldo pendientes
        case "$(respaldo estado)" in
            ninguno|preparado) FIRST_INSTALL=1 ;;
        esac
        STAGE="preparar"
        backup_originals
        prepare_theme_engine
        STAGE="instalar"
        respaldo despejar
        if [ -n "$EXISTING_SHELL_DIR" ] && [ "$EXISTING_SHELL_DIR" != "$SHELL_DIR" ]; then
            echo "Reutilizando la shell de $EXISTING_SHELL_DIR"
            echo "No se crea una copia en $SHELL_DIR"
            if [ -f "$EXISTING_SHELL_DIR/scripts/caparazon-shell" ]; then
                # chmod sobre un enlace cambiaria el archivo de otro sitio.
                [ -L "$EXISTING_SHELL_DIR/scripts/caparazon-shell" ] \
                    || chmod 755 "$EXISTING_SHELL_DIR/scripts/caparazon-shell"
            else
                # El lanzador lo ejecuta systemd como ExecStart: si falta,
                # el servicio no arranca (203/EXEC).
                mkdir -p "$EXISTING_SHELL_DIR/scripts"
                install -m755 "$REPO/scripts/caparazon-shell" \
                    "$EXISTING_SHELL_DIR/scripts/caparazon-shell"
            fi
        else
            install_shell
            install_autostart
        fi
        install_shell_service "$ACTIVE_SHELL_DIR"
        install_scale
        install_shortcut "$ACTIVE_SHELL_DIR"
        refresh_shortcut_hint
        install_bridge
        respaldo abrir-tanda
        install_niri_config
        install_niri_icon_theme
        respaldo cerrar-tanda
        install_updater "$ACTIVE_SHELL_DIR"
        install_theme
        apply_panel_choice
        respaldo sellar
        STAGE=""
        echo
        echo "Listo. Para probarla ahora mismo:"
        echo "  quickshell -p $ACTIVE_SHELL_DIR"
        echo
        echo "En el siguiente inicio de sesion arrancara sola."
        echo "Para volver a como estaba todo: ./install.sh desinstalar"
        if is_kde_session; then
            echo "Atajo global: $MENU_SHORTCUT_KEY abre el menu central."
        else
            echo "Atajos: Mod+Space (menu central) y Mod+Shift+E (energia) en ~/.config/niri/config.kdl"
        fi
        ;;
    desinstalar)
        respaldo comprobar
        if [ "$SIMULATE" -eq 1 ]; then
            echo "Simulacion: esto es lo que haria desinstalar. No se escribe nada."
        else
            respaldo pendientes
        fi
        if [ "$(respaldo estado)" = "ninguno" ]; then
            report_without_backup
            exit 0
        fi
        trap '' PIPE
        announce "Quitando Caparazon"
        [ "$SIMULATE" -eq 1 ] \
            || announce "Ctrl+C no lo interrumpe: a medias seria peor. Acaba en unos segundos."
        uninstall || exit 1
        [ "$SIMULATE" -eq 0 ] || exit 0
        report_leftovers
        echo "Listo."
        ;;
    help)
        usage
        ;;
esac
