"""Contrato de `caparazon-wm watch`: ventanas y escritorios en un proceso.

Los falsos dbus-monitor y niri leen de un FIFO: el test decide cuándo llega
cada señal y sólo espera a salidas concretas, nunca un tiempo fijo.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BIN = REPOSITORY_ROOT / "integration" / "bin"
CLI = BIN / "caparazon-wm.py"
LIMIT = 20.0

# El escritorio actual sale de un fichero, para cambiarlo desde el test.
BUSCTL_KWIN = """#!/bin/sh
case "$*" in
  *" desktops"*)
    echo '{"type":"v","data":[{"type":"a(uss)","data":[[0,"a","Uno"],[1,"b","Dos"]]}]}' ;;
  *" current"*)
    read -r id < "$FAKE_DIR/current"
    echo '{"type":"v","data":[{"type":"s","data":"'"$id"'"}]}' ;;
  *) echo 's "DP-1"' ;;
esac
"""
BUSCTL_FAIL = "#!/bin/sh\nexit 1\n"
FOLLOW_EVENTS = 'echo $$ >> "$FAKE_DIR/pids"\nexec /bin/cat "$FAKE_DIR/events"\n'
MONITOR = "#!/bin/sh\n" + FOLLOW_EVENTS
MONITOR_DEAD = '#!/bin/sh\necho $$ >> "$FAKE_DIR/pids"\n'
NIRI = f"""#!/bin/sh
case "$*" in
  *version*) echo 26.04 ;;
  *event-stream*)
    {FOLLOW_EVENTS} ;;
  *focused-window*) echo '{{"app_id":"kitty","title":"Terminal"}}' ;;
  *workspaces*)
    echo '[{{"id":10,"idx":1,"output":"DP-1","is_active":true,"is_focused":true}}]' ;;
  *windows*) echo '[{{"id":7,"app_id":"kitty","workspace_id":10}}]' ;;
  *) exit 1 ;;
esac
"""
SIGNAL = (
    b"signal time=1 path=/VirtualDesktopManager; member=currentChanged\n"
    b'   string "b"\n'
)


class Session:
    """Una sesión falsa y, dentro, los procesos `watch` que se lancen."""

    def __init__(self, root: Path, fakes: dict[str, str]) -> None:
        self.root = root
        self.procs: list[subprocess.Popen[bytes]] = []
        self.buffer = b""
        bindir = root / "bin"
        bindir.mkdir()
        # PATH cerrado: ningún binario real del sistema interviene.
        for tool in ("python3", "setpriv"):
            found = shutil.which(tool)
            if found:
                (bindir / tool).symlink_to(found)
        for name, body in fakes.items():
            (bindir / name).write_text(body, encoding="utf-8")
            (bindir / name).chmod(0o755)
        (root / ".cache").mkdir()
        os.mkfifo(root / "events")
        self.set_desktop("a")
        self.env = {
            "PATH": str(bindir),
            "HOME": str(root),
            "FAKE_DIR": str(root),
            "XDG_RUNTIME_DIR": str(root),
            "LANG": "C.UTF-8",
        }

    def set_desktop(self, desktop: str) -> None:
        self._replace(self.root / "current", desktop + "\n")

    def set_windows(self, *app_ids: str) -> None:
        self._replace(
            self.root / ".cache" / "ezku-desktops.json",
            json.dumps(
                {
                    "bootId": Path("/proc/sys/kernel/random/boot_id")
                    .read_text(encoding="utf-8")
                    .strip(),
                    "active": {"class": app_ids[0], "caption": "Título"},
                    "windows": list(app_ids),
                }
            ),
        )

    @staticmethod
    def _replace(path: Path, text: str) -> None:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)

    def run(self, *args: str) -> str:
        return subprocess.run(  # noqa: S603
            [sys.executable, str(CLI), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=LIMIT,
            check=True,
        ).stdout

    def watch(self, command: list[str] | None = None) -> subprocess.Popen[bytes]:
        proc = subprocess.Popen(  # noqa: S603
            command or [sys.executable, str(CLI), "watch"],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.procs.append(proc)
        return proc

    def message(self) -> dict[str, Any] | None:
        """La siguiente línea de watch; None si terminó."""
        out = self.procs[-1].stdout
        assert out is not None
        while b"\n" not in self.buffer:
            assert select.select([out], [], [], LIMIT)[0], "watch no emite"
            chunk = os.read(out.fileno(), 65536)
            if not chunk:
                return None
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        message = json.loads(line)
        assert set(message) == {"type", "state"}
        assert message["type"] in ("windows", "workspaces")
        return message

    def until(self, kind: str, key: str, value: object) -> list[dict[str, Any]]:
        """Mensajes hasta el primero de ese tipo con ese valor, incluido."""
        seen: list[dict[str, Any]] = []
        while True:
            message = self.message()
            assert message is not None, f"watch terminó sin {key}={value}"
            seen.append(message)
            if message["type"] == kind and message["state"][key] == value:
                return seen

    def child_pids(self) -> list[int]:
        try:
            return [int(pid) for pid in (self.root / "pids").read_text().split()]
        except OSError:
            return []

    def close(self) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()
        for pid in self.child_pids():
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)


def _alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return False
    return stat.rpartition(")")[2].split()[0] != "Z"


def _eventually(condition: Any) -> bool:
    deadline = time.monotonic() + LIMIT
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


@pytest.fixture
def sessions(tmp_path: Path) -> Iterator[Any]:
    opened: list[Session] = []

    def start(**fakes: str) -> Session:
        root = tmp_path / f"s{len(opened)}"
        root.mkdir()
        session = Session(
            root, {name.replace("_", "-"): body for name, body in fakes.items()}
        )
        opened.append(session)
        return session

    yield start
    for session in opened:
        session.close()


def test_kwin_tags_the_same_state_as_the_subcommands(sessions: Any) -> None:
    session = sessions(busctl=BUSCTL_KWIN, dbus_monitor=MONITOR)
    session.set_windows("kitty", "kitty", "firefox")
    session.watch()

    first = {m["type"]: m["state"] for m in (session.message(), session.message())}

    assert first == {
        "windows": json.loads(session.run("windows")),
        "workspaces": json.loads(session.run("workspaces")),
    }
    assert first["windows"]["appIds"] == ["kitty", "kitty", "firefox"]
    assert first["workspaces"]["current"] == "a"


def test_kwin_groups_a_burst_and_keeps_the_last_state(sessions: Any) -> None:
    session = sessions(busctl=BUSCTL_KWIN, dbus_monitor=MONITOR)
    session.watch()
    session.until("workspaces", "current", "a")

    with (session.root / "events").open("wb", buffering=0) as events:
        session.set_desktop("b")
        events.write(SIGNAL * 20)
        session.until("workspaces", "current", "b")
        session.set_desktop("a")
        events.write(SIGNAL * 20)
        # Una emisión por línea dejaría aquí el resto de las de "b".
        assert len(session.until("workspaces", "current", "a")) == 1

        session.set_windows("kitty")
        assert len(session.until("windows", "appIds", ["kitty"])) == 1


@pytest.mark.parametrize("monitor", [None, MONITOR_DEAD])
def test_kwin_windows_survive_without_dbus_monitor(
    sessions: Any, monitor: str | None
) -> None:
    fakes = {"busctl": BUSCTL_KWIN}
    if monitor:
        fakes["dbus_monitor"] = monitor
    session = sessions(**fakes)
    session.set_windows("kitty")
    proc = session.watch()
    session.until("windows", "appIds", ["kitty"])
    if monitor:
        assert _eventually(
            lambda: session.child_pids() and not _alive(session.child_pids()[0])
        )

    session.set_windows("firefox")
    session.until("windows", "appIds", ["firefox"])
    assert proc.poll() is None


def test_kwin_relaunches_dbus_monitor_when_it_dies(sessions: Any) -> None:
    session = sessions(busctl=BUSCTL_KWIN, dbus_monitor=MONITOR)
    session.watch(
        [
            sys.executable,
            "-c",
            f"import sys; sys.path.insert(0, {str(BIN)!r}); import caparazon_wm as m;"
            "m.WATCH_RETRY = 0.05; sys.exit(m.watch())",
        ]
    )
    session.until("workspaces", "current", "a")
    for desktop in ("b", "a"):
        session.set_desktop(desktop)
        # Al cerrar el FIFO, el falso monitor termina.
        with (session.root / "events").open("wb", buffering=0) as events:
            events.write(SIGNAL)
        session.until("workspaces", "current", desktop)
    assert len(session.child_pids()) >= 2


def test_niri_shares_one_event_stream(sessions: Any) -> None:
    session = sessions(busctl=BUSCTL_FAIL, niri=NIRI)
    proc = session.watch()

    with (session.root / "events").open("wb", buffering=0) as events:
        events.write(b'{"CastsChanged":{}}\n{"WindowClosed":{"id":1}}\n')
        only_windows = session.message()
        # Una línea partida en dos lecturas sigue siendo un solo evento.
        events.write(b'{"Workspaces')
        events.write(b'Changed":{"workspaces":[]}}\n')
        only_workspaces = session.message()
        events.write(b'{"WorkspaceActivated":{"id":10}}\n' * 20)
        both = [session.message(), session.message()]
    # Cerrado el event-stream, watch termina y no queda nada por emitir.
    assert session.message() is None
    assert proc.wait(timeout=LIMIT) == 0

    windows = {"type": "windows", "state": json.loads(session.run("windows"))}
    workspaces = {
        "type": "workspaces",
        "state": json.loads(session.run("workspaces")),
    }
    assert windows["state"]["appIds"] == ["kitty"]
    assert workspaces["state"]["current"] == "10"
    assert only_windows == windows
    assert only_workspaces == workspaces
    assert both == [windows, workspaces]
    assert len(session.child_pids()) == 1


def test_niri_emits_the_last_event_before_ending(sessions: Any) -> None:
    session = sessions(busctl=BUSCTL_FAIL, niri=NIRI)
    session.watch()
    with (session.root / "events").open("wb", buffering=0) as events:
        events.write(b'{"WindowFocusChanged":{"id":7}}')
    assert session.message()["type"] == "windows"
    assert session.message()["type"] == "workspaces"
    assert session.message() is None


@pytest.mark.parametrize("ending", ["sigterm", "sigkill", "closed-pipe"])
@pytest.mark.parametrize("compositor", ["kwin", "niri"])
def test_no_child_outlives_the_watcher(
    sessions: Any, compositor: str, ending: str
) -> None:
    if ending == "sigkill" and not shutil.which("setpriv"):
        pytest.skip("sin setpriv")
    if compositor == "kwin":
        session = sessions(busctl=BUSCTL_KWIN, dbus_monitor=MONITOR)
    else:
        session = sessions(busctl=BUSCTL_FAIL, niri=NIRI)
    proc = session.watch()
    # Con el FIFO abierto y callado, el hijo no moriría por su cuenta.
    with (session.root / "events").open("wb", buffering=0) as events:
        events.write(b'{"WindowsChanged":{"windows":[]}}\n')
        assert session.message() is not None
        (child,) = session.child_pids()
        assert _alive(child)

        if ending == "closed-pipe":
            proc.stdout.close()
            assert proc.wait(timeout=LIMIT) == 0
            assert proc.stderr.read() == b""
        elif ending == "sigterm":
            proc.terminate()
            assert proc.wait(timeout=LIMIT) == 128 + signal.SIGTERM
            assert proc.stderr.read() == b""
        else:
            proc.kill()
            proc.wait()
        assert _eventually(lambda: not _alive(child))
