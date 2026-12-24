"""Runs Rex for Windows in a throwaway desktop, and drives and inspects it.

Everything lives in one scratch directory: the headless compositor, a private
Rex server, the Wine prefix, HOME and every XDG directory. Nothing touches the
user's own session, and only processes started here are ever stopped.

The app's own log is never printed, as it may name the private update feed.
"""

import dataclasses
import json
import os
import re
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image
from wayland import Input, socket_in

WIDTH, HEIGHT = 1600, 1000
LABEL = "gui-test"
SHELL_FLAVOR = "com.superlogical.terminal.shell"
# In the environment of everything started here, to find it again.
MARKER = "REX_GUI_TEST_ROOT"
KEEP = ("PATH", "USER", "LOGNAME", "LOCALE_ARCHIVE", "SSL_CERT_FILE", "NIX_SSL_CERT_FILE")

ELEMENT = re.compile(
    r"^\s*(?P<name>\S.*?) rect=\((?P<x>-?\d+),(?P<y>-?\d+) (?P<w>\d+)x(?P<h>\d+)\)"
    r"(?:.*? role=(?P<role>\w+))?(?:.*? label=\"(?P<label>.*)\")?"
)


def wait_for[T](what: str, check: Callable[[], T | None], timeout: float = 15) -> T:
    """Poll check until it returns something true, and return that."""
    deadline = time.monotonic() + timeout
    while True:
        if result := check():
            return result
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout:g} s waiting for {what}")
        time.sleep(0.1)


@dataclasses.dataclass(frozen=True)
class Element:
    """Something the app shows, from its own dump of its UI tree."""

    name: str
    role: str
    label: str
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2


class Desktop:
    """A headless sway and a private Rex server."""

    def __init__(self, root: Path, gpu: bool = False) -> None:
        self.root = root
        self.runtime = root / "run"
        self.socket = self.runtime / "rex" / "server.sock"
        self.runtime.mkdir(mode=0o700)
        self.env = {k: v for k in KEEP if (v := os.environ.get(k))}
        self.env |= {
            MARKER: str(root),
            "LANG": "C.UTF-8",
            "TERM": "xterm-256color",
            "SHELL": "bash",
            "HOME": str(root / "home"),
            "XDG_RUNTIME_DIR": str(self.runtime),
        }
        for name in ("config", "state", "cache", "data"):
            self.env[f"XDG_{name.upper()}_HOME"] = str(root / name)
        (root / "home").mkdir()
        if not gpu:
            self.env |= {
                "VK_DRIVER_FILES": os.environ["REX_GUI_VULKAN"],
                "LIBGL_ALWAYS_SOFTWARE": "1",
                "WLR_RENDERER": "pixman",
            }
        self.input: Input | None = None

    def start(self) -> None:
        config = self.root / "sway.conf"
        config.write_text(
            "xwayland disable\n"
            f"output HEADLESS-1 resolution {WIDTH}x{HEIGHT} position 0 0 bg #000000 solid_color\n"
            "default_border none\n"
        )
        self.spawn(
            ["sway", "-c", str(config)],
            "sway.log",
            WLR_BACKENDS="headless",
            WLR_LIBINPUT_NO_DEVICES="1",
        )
        display = wait_for("the compositor", lambda: socket_in(self.runtime), 30)
        ipc = wait_for("sway's IPC", lambda: next(self.runtime.glob("sway-ipc.*.sock"), None))
        self.env |= {"WAYLAND_DISPLAY": display.name, "SWAYSOCK": str(ipc)}
        self.input = Input(display, WIDTH, HEIGHT)
        self.spawn(["rex", "server", "run", "--restore=false"], "server.log")
        wait_for("the Rex server", lambda: self.socket.is_socket() and self.rex_ready(), 30)

    def rex_ready(self) -> bool:
        return self.run("rex", "--autostart=false", "ls", check=False).returncode == 0

    def spawn(self, argv: list[str], log: str, **env: str) -> subprocess.Popen[bytes]:
        with (self.root / log).open("ab") as out:
            return subprocess.Popen(
                argv,
                env=self.env | env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

    def run(
        self, *argv: str, check: bool = True, text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            argv, env=self.env, input=text, capture_output=True, text=True, timeout=30
        )
        if check and result.returncode:
            raise AssertionError(f"{' '.join(argv[:6])} failed: {result.stderr.strip()[:500]}")
        return result

    def rex(self, *args: str) -> str:
        return self.run("rex", "--autostart=false", *args).stdout

    def rex_json(self, *args: str) -> Any:
        return json.loads(self.rex(*args, "--json"))

    def sway(self, command: str) -> None:
        self.run("swaymsg", command)

    def copy(self, text: str) -> None:
        """Put text on this desktop's clipboard, not the user's."""
        # wl-copy stays in the background to serve it; don't wait for its output.
        subprocess.run(
            ["wl-copy"],
            env=self.env,
            input=text.encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=30,
        )

    def screenshot(self, path: Path) -> Image.Image:
        self.run("grim", str(path))
        with Image.open(path) as image:
            return image.convert("RGB")

    def processes(self, *names: str) -> list[int]:
        """Processes started here, with one of names in their command line."""
        found = []
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            try:
                environ = (proc / "environ").read_bytes().split(b"\0")
                command = (proc / "cmdline").read_bytes().decode(errors="replace")
            except OSError:
                continue
            ours = f"{MARKER}={self.root}".encode() in environ
            if ours and (not names or any(name in command for name in names)):
                found.append(int(proc.name))
        return found

    def stop(self) -> None:
        if self.input:
            self.input.close()
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for pid in self.processes():
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    continue
            deadline = time.monotonic() + 5
            while self.processes() and time.monotonic() < deadline:
                time.sleep(0.1)


class App:
    """Rex for Windows, started with rex-wine's own launcher."""

    WINE = ("rexapp.exe", "rex-bridge", "wineserver", "winedevice", "services.exe")

    def __init__(self, desktop: Desktop) -> None:
        self.desktop = desktop
        self.log = desktop.root / "app.log"
        self.process: subprocess.Popen[bytes] | None = None
        self.starts = 0

    @property
    def input(self) -> Input:
        assert self.desktop.input
        return self.desktop.input

    # Starting and stopping

    @property
    def label(self) -> str:
        """Its name for `rex -C`: new each start, as the server remembers closed apps a while."""
        return f"{LABEL}-{self.starts}"

    def start(self, launcher: str = "REX_GUI_LAUNCHER", **env: str) -> None:
        self.log.write_bytes(b"")
        self.starts += 1
        self.process = self.desktop.spawn(
            [
                os.environ[launcher],
                f"--config:client.label={self.label}",
                "--config:client.remote_control=true",
            ],
            self.log.name,
            REX_WINE_SOCKET=str(self.desktop.socket),
            REX_WINE_DRIVER="wayland",
            **env,
        )
        wait_for("the app to connect to the server", self._started, 180)
        wait_for("the app's first frame", lambda: "First frame took" in self.log_text(), 60)

    def _started(self) -> bool:
        assert self.running(), "the launcher exited before the app connected"
        return self.client() is not None

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def client(self) -> dict[str, Any] | None:
        """The app as the server sees it, while it's connected."""
        for client in self.desktop.rex_json("client", "ls")["clients"]:
            info = client["info"]
            if info.get("label") == self.label and client["connection_state"] == "connected":
                return info
        return None

    def close(self) -> int:
        """Close the window as a compositor does; the launcher's exit status."""
        assert self.process
        self.desktop.sway('[app_id="rexapp.exe"] kill')
        return self.process.wait(timeout=30)

    def log_text(self) -> str:
        return self.log.read_text(errors="replace")

    # What it shows

    def do(self, action: str, **args: object) -> str:
        pairs = [f"{k}={v}" for k, v in args.items()]
        return self.desktop.rex("-C", self.label, "do", action, *pairs)

    def elements(self) -> list[Element]:
        tree = json.loads(self.do("client.debug.ui_tree"))
        return [
            Element(
                m["name"], m["role"] or "", m["label"] or "",
                *(int(m[k]) for k in ("x", "y", "w", "h")),
            )
            for m in map(ELEMENT.match, tree.splitlines())
            if m
        ]  # fmt: skip

    def tabs(self) -> list[Element]:
        return sorted((e for e in self.elements() if e.role == "Tab"), key=lambda e: e.x)

    def pane_header(self, block: str) -> Element:
        """The icon in a pane's header, where it can be dragged."""
        name = f"Pane__icon_{block}"
        return wait_for(
            "the pane's header", lambda: next((e for e in self.elements() if e.name == name), None)
        )

    def drag(self, start: tuple[float, float], *path: tuple[float, float]) -> None:
        """Drag from start through path, and drop at its end."""
        self.input.move(*start)
        time.sleep(0.3)
        self.input.button(True)
        try:
            self.input.glide(start[0] + 15, start[1] + 5, 5)
            for point in path:
                self.input.glide(*point)
                time.sleep(0.4)
        finally:
            self.input.button(False)


class Session:
    """A Rex session of a test's own, open in the app."""

    def __init__(self, app: App) -> None:
        self.app = app
        self.desktop = app.desktop
        # Away from the tabs, whose hover cards would cover the terminal.
        app.input.move(WIDTH / 2, HEIGHT - 20)
        before = self._ids()
        app.do("session.new")
        self.id = wait_for("the new session", lambda: next(iter(self._ids() - before), None))
        # The app hears of it a little after the server has it.
        wait_for("the app to open the session", self._select)
        self.first = wait_for("its terminal", self.blocks)[0]
        self.ready(self.first)

    def _select(self) -> bool:
        select = ("do", "session.select", f"session_id={self.id}")
        argv = ("rex", "--autostart=false", "-C", self.app.label, *select)
        return self.desktop.run(*argv, check=False).returncode == 0

    def _ids(self) -> set[str]:
        return {s["session_id"] for s in self.desktop.rex_json("ls")["sessions"]}

    def layout(self) -> list[list[str]]:
        """The blocks in each window (tab), in order."""
        windows = self.desktop.rex_json("window", "ls", "-s", self.id)["windows"]
        return [[b["block_id"] for w in win["layers"] for b in w["blocks"]] for win in windows]

    def blocks(self) -> list[str]:
        return [block for window in self.layout() for block in window]

    def _added(self, action: str) -> str:
        before = set(self.blocks())
        self.app.do(action)
        block = wait_for(action, lambda: next(iter(set(self.blocks()) - before), None))
        self.ready(block)
        return block

    def new_tab(self) -> str:
        return self._added("client.tab.new")

    def split_right(self) -> str:
        return self._added("pane.split.right")

    def expect_layout(self, *windows: list[str]) -> None:
        expected = list(windows)
        try:
            wait_for("the layout", lambda: self.layout() == expected)
        except AssertionError:
            assert self.layout() == expected
        wait_for("the tabs", lambda: self._tabs_settled(len(expected)))

    def _tabs_settled(self, number: int) -> bool:
        """Whether the app shows this many tabs, and they've stopped moving."""
        tabs = self.app.tabs()
        time.sleep(0.15)
        return len(tabs) == number and tabs == self.app.tabs()

    # Terminals

    def text(self, block: str) -> str:
        return self.desktop.rex("capture", "-b", block, "--trim")

    def expect_text(self, block: str, text: str, timeout: float = 15) -> None:
        try:
            wait_for("the text", lambda: text in self.text(block), timeout)
        except AssertionError:
            assert text in self.text(block)

    def ready(self, block: str) -> None:
        """Wait for the shell, and give it a prompt that's easy to recognise."""
        # Split in the command, so that only its output matches.
        self.submit(block, "PS1='$ '; clear; echo rea''dy")
        self.expect_text(block, "ready")

    def submit(self, block: str, command: str) -> None:
        self.desktop.rex("send", "-b", block, "--submit", command)

    def kill(self) -> None:
        self.desktop.rex("kill", self.id)
