"""rex-bench: measure Rex for Windows under rex-wine.

Starts a private Rex server and a scratch rex-wine (its own Wine prefix and
app folder) in a scratch directory, opens the app fullscreen with four panes,
and for each configuration (a config.ini) runs workloads in the panes while
measuring:

- the app's CPU use (utime + stime of rexapp.exe, % of one core);
- frames: the time of every present, from a Vulkan layer (presentlog);
- latency: from sending a key to the first presented frame that shows it, by
  hashing a region of every frame in the layer (a separate start of the app,
  since hashing costs CPU). Keys go through `rex send`, and with --keyboard
  also through the real keyboard path (wtype; niri only).

It never touches your own Rex server, sessions, Wine prefix or clipboard: the
server, the app and every `rex` command run with HOME, XDG_* and
XDG_RUNTIME_DIR in the scratch directory, and only processes with the scratch
WINEPREFIX are stopped. It does use your screen, and --keyboard types real
keys. See bench/README.md.

Run it with `nix run .#bench -- --help`.
"""

import argparse
import contextlib
import datetime
import itertools
import json
import os
import platform
import random
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

PANES = ("main", "right", "below", "corner")
# Probes per measurement, and seconds per CPU sample.
PROBES = 30
WINDOW = 15.0
SETTLE = 10.0
KEYS = "abcdefghijklmnopqrstuvwxyz0123456789"

# rex-wine seeds config.ini with this (pkgs/rex-wine/initial-config.ini).
BASE_CONFIG = "[win32]\nvsync = false\n"

EFFECTS_OFF = """\
[]
disable_animations = true
smooth_scrolling = false
cursor_blink = false
cursor_shader = off
show_cursor_trail = false
use_transparent_background = false
use_transparent_terminal_background = false
use_backdrop_blur = false
background_opacity = 1.00
max_fps = 0

[dev]
use_tiled_rendering = false
"""

# Changes from BASE_CONFIG, as config.ini text.
PRESETS = {
    "baseline": "",
    "vsync-on": "[win32]\nvsync = true\n",
    "cursor-blink-off": "[]\ncursor_blink = false\n",
    "animations-off": "[]\ndisable_animations = true\n",
    "smooth-scrolling-off": "[]\nsmooth_scrolling = false\n",
    "cursor-trail-off": "[]\nshow_cursor_trail = false\n",
    "opaque": "[]\nuse_transparent_background = false\n",
    "blur-off": "[]\nuse_backdrop_blur = false\n",
    "tiled-off": "[dev]\nuse_tiled_rendering = false\n",
    "effects-off": EFFECTS_OFF,
}

SCENARIOS = {
    "idle": "nothing running",
    "typing": "10 characters/s into main through `rex send` (CPU only)",
    "agent": "an agent-like stream in one pane (~60 words/s in bursts, a status line at 10 Hz)",
    "build": "a build log in one pane (500 long colored lines/s, half the time)",
    "busy": "agent, build log and `less +F` on a growing file (200 lines/s) at once",
    "pager": "`less -S` on a big file in main; latency of `j` and space",
    "flood": "one pane printing unique lines as fast as it can (CPU only)",
    "pagers": "`less +F` in all four panes, each file growing by 200 lines/s (CPU only)",
}
# Scenarios with latency probes, and whether --keyboard probes them too.
LATENCY = {"idle": True, "agent": False, "build": False, "busy": True, "pager": True}


def log(*args: object) -> None:
    print("rex-bench:", *args, file=sys.stderr, flush=True)


def fail(message: str) -> NoReturn:
    log(message)
    sys.exit(1)


# config.ini


def parse_ini(text: str) -> dict[str, dict[str, str]]:
    """config.ini text as {section: {key: value}}; "" is the global section,
    which [] and [*] return to."""
    sections: dict[str, dict[str, str]] = {"": {}}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if match := re.fullmatch(r"\[([^\]]*)\]", line):
            section = "" if match[1] in ("", "*") else match[1]
            sections.setdefault(section, {})
        elif "=" in line:
            key, value = line.split("=", 1)
            sections.setdefault(section, {})[key.strip()] = value.strip()
        else:
            fail(f"not a config.ini line: {raw!r}")
    return sections


def config_text(change: str) -> str:
    sections = parse_ini(BASE_CONFIG)
    for section, keys in parse_ini(change).items():
        sections.setdefault(section, {}).update(keys)
    lines = [f"{k} = {v}" for k, v in sections.pop("").items()]
    for section, keys in sections.items():
        lines += ["", f"[{section}]", *(f"{k} = {v}" for k, v in keys.items())]
    return "\n".join(lines).strip() + "\n"


# The scratch environment


class Scratch:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.home = self.root / "home"
        self.runtime = self.root / "run"
        self.data = self.root / "data"  # rex-wine's dataDir
        self.app = self.root / "app"  # rex-wine's appDir
        self.presents = self.root / "presents"
        self.prefix = self.data / "prefix"
        self.socket = self.runtime / "rex" / "server.sock"
        self.env = self._env()

    def _env(self) -> dict[str, str]:
        display = os.environ.get("WAYLAND_DISPLAY", "")
        if not display:
            fail("needs a Wayland session (WAYLAND_DISPLAY is unset)")
        wayland = Path(display)
        if not wayland.is_absolute():
            runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            wayland = Path(runtime) / display
        if not wayland.exists():
            fail(f"no Wayland socket at {wayland}")
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("REX_", "XDG_", "WINE")) and k not in ("DISPLAY", "SWAYSOCK")
        }
        env.update(
            HOME=str(self.home),
            XDG_RUNTIME_DIR=str(self.runtime),
            XDG_CONFIG_HOME=str(self.root / "config"),
            XDG_STATE_HOME=str(self.root / "state"),
            XDG_CACHE_HOME=str(self.root / "cache"),
            XDG_DATA_HOME=str(self.root / "share"),
            # The real compositor, by absolute path (XDG_RUNTIME_DIR is ours).
            WAYLAND_DISPLAY=str(wayland),
            REX_WINE_SOCKET=str(self.socket),
            REX_WINE_DRIVER="wayland",
        )
        return env

    def create(self) -> None:
        for d in (self.home, self.data, self.app, self.presents):
            d.mkdir(parents=True, exist_ok=True)
        self.runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.runtime.chmod(0o700)

    def is_scratch(self, pid: int) -> bool:
        return f"WINEPREFIX={self.prefix}".encode() in proc_environ(pid)

    def pids(self, pattern: str) -> list[int]:
        """Processes whose command line matches pattern and that run in the
        scratch prefix."""
        found = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode()
            except OSError:
                continue
            if re.search(pattern, cmdline) and self.is_scratch(int(entry.name)):
                found.append(int(entry.name))
        return sorted(found)


def proc_environ(pid: int) -> list[bytes]:
    try:
        return Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except OSError:
        return []


def cpu_ticks(pid: int) -> int:
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def sample_cpu(pid: int, seconds: float) -> float:
    """The process's CPU use over the next seconds, in % of one core."""
    start, t0 = cpu_ticks(pid), time.monotonic()
    time.sleep(seconds)
    return 100 * (cpu_ticks(pid) - start) / os.sysconf("SC_CLK_TCK") / (time.monotonic() - t0)


def run(argv: list[str], env: dict[str, str] | None = None, timeout: float = 30) -> str:
    """argv's stdout, or "" if it failed or is missing."""
    try:
        out = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


# niri


def niri(*args: str) -> Any:
    out = run(["niri", "msg", "-j", *args])
    return json.loads(out) if out else None


def has_niri() -> bool:
    return bool(os.environ.get("NIRI_SOCKET")) and shutil.which("niri") is not None


def niri_output() -> dict[str, Any] | None:
    """The focused output's name, mode and scale."""
    out = niri("focused-output")
    if not isinstance(out, dict):
        return None
    modes, current = out.get("modes") or [], out.get("current_mode")
    mode = modes[current] if isinstance(current, int) and current < len(modes) else {}
    return {
        "name": out.get("name"),
        "width": mode.get("width"),
        "height": mode.get("height"),
        "refresh": round(mode.get("refresh_rate", 0) / 1000, 2),
        "scale": (out.get("logical") or {}).get("scale"),
        "logical": [(out.get("logical") or {}).get(k) for k in ("width", "height")],
    }


def niri_window(pid: int) -> dict[str, Any] | None:
    windows = niri("windows") or []
    return next((w for w in windows if w.get("pid") == pid), None)


# The private server, the launcher and the app


class Rex:
    """`rex` commands against the private server."""

    def __init__(self, exe: str, scratch: Scratch) -> None:
        self.exe, self.scratch = exe, scratch

    def __call__(self, *args: str, check: bool = True) -> str:
        out = subprocess.run(
            [self.exe, *args], env=self.scratch.env, capture_output=True, text=True, timeout=30
        )
        if check and out.returncode:
            raise RuntimeError(f"rex {shlex.join(args)}: {out.stderr.strip()}")
        return out.stdout.strip()

    def send(self, pane: str, text: str, submit: bool = False) -> None:
        self("send", "-b", pane, *(["--submit"] if submit else []), text)

    def labels(self) -> set[str]:
        out = self("block", "ls", "--json", check=False)
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return set()
        found: set[str] = set()

        def walk(x: object) -> None:
            if isinstance(x, dict):
                if isinstance(x.get("label"), str):
                    found.add(x["label"])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(data)
        return found


def socket_alive(path: Path) -> bool:
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.connect(str(path))
        except OSError:
            return False
    return True


def start_server(rex: Rex, scratch: Scratch) -> subprocess.Popen[bytes]:
    if scratch.socket.exists():
        if socket_alive(scratch.socket):
            fail(f"a scratch server is already running at {scratch.socket}; run with --cleanup")
        scratch.socket.unlink()
    log_file = (scratch.root / "server.log").open("ab")
    server = subprocess.Popen(
        [rex.exe, "server", "run", "--restore=false"],
        env=scratch.env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(300):
        if socket_alive(scratch.socket):
            return server
        if server.poll() is not None:
            fail(f"the private Rex server exited; see {scratch.root / 'server.log'}")
        time.sleep(0.1)
    server.terminate()
    fail("the private Rex server didn't start")


def build_launcher(flake: str, scratch: Scratch) -> Path:
    """A rex-wine from flake with its data and app folder in the scratch
    directory, no seeded config.ini and no desktop entry."""
    expr = f"""
      let flake = builtins.getFlake {json.dumps(flake)}; in
      flake.packages.${{builtins.currentSystem}}.rex-wine.override {{
        dataDir = {json.dumps(str(scratch.data))};
        appDir = {json.dumps(str(scratch.app))};
        initialConfig = "";
        desktopEntry = false;
      }}"""
    log(f"building a scratch launcher from {flake}")
    out = subprocess.run(
        ["nix", "--extra-experimental-features", "nix-command flakes", "build", "--no-link",
         "--print-out-paths", "--impure", "--expr", expr],
        stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    if out.returncode:
        fail("couldn't build the launcher (is the app in the Nix store? see `nix run .#fetch-app`)")
    return Path(out.stdout.strip().splitlines()[-1]) / "bin" / "rex-wine"


def check_launcher(launcher: Path, scratch: Scratch) -> None:
    """Refuse a launcher whose data folder isn't the scratch one: it could be
    the user's own prefix."""
    try:
        text = launcher.resolve().read_text()
    except OSError as e:
        fail(f"can't read the launcher: {e}")
    if not re.search(rf"^\s*data='?{re.escape(str(scratch.data))}'?$", text, re.M):
        fail(
            f"{launcher} doesn't keep its prefix in {scratch.data}. Build it with "
            f'.override {{ dataDir = "{scratch.data}"; appDir = "{scratch.app}"; '
            'initialConfig = ""; desktopEntry = false; }, or leave out --launcher.'
        )


class PresentLog:
    """The layer's log: (time ns, hash or None) per present."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pos = 0
        self.entries: list[tuple[int, str | None]] = []
        self.extent: tuple[int, int] | None = None
        self.notes: list[str] = []

    def update(self) -> list[tuple[int, str | None]]:
        try:
            with self.path.open() as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return self.entries
        cut = data.rfind("\n") + 1
        self.pos += len(data[:cut].encode())
        for line in data[:cut].splitlines():
            if line.startswith("#"):
                if match := re.match(r"# swapchain (\d+)x(\d+)", line):
                    self.extent = (int(match[1]), int(match[2]))
                else:
                    self.notes.append(line[2:])
                continue
            parts = line.split()
            if parts:
                self.entries.append((int(parts[0]), parts[1] if len(parts) > 1 else None))
        return self.entries

    def frames(self, t0: float, t1: float) -> dict[str, float]:
        """Presents per second and the gaps between them (ms) from t0 to t1
        (time.monotonic())."""
        ts = [t for t, _ in self.update() if t0 * 1e9 <= t <= t1 * 1e9]
        gaps = sorted((b - a) / 1e6 for a, b in itertools.pairwise(ts))

        def pct(q: float) -> float:
            return round(gaps[min(len(gaps) - 1, int(q * len(gaps)))], 1) if gaps else 0.0

        return {
            "fps": round(len(ts) / (t1 - t0), 1),
            "p50": pct(0.5),
            "p95": pct(0.95),
            "p99": pct(0.99),
            "max": round(gaps[-1], 1) if gaps else 0.0,
        }

    def probe(
        self, action: Callable[[], None], window: float = 1.0, timeout: float = 2.0
    ) -> float | None:
        """Run action; ms from just before it to the first present whose hash
        wasn't seen in the window seconds before it (nor is the current one),
        or None if there's none within timeout."""
        self.update()
        t0 = time.monotonic_ns()
        known = {h for t, h in self.entries if t > t0 - window * 1e9}
        if self.entries:
            known.add(self.entries[-1][1])
        start = len(self.entries)
        action()
        while time.monotonic_ns() < t0 + timeout * 1e9:
            self.update()
            for t, h in self.entries[start:]:
                if t > t0 and h is not None and h not in known:
                    return round((t - t0) / 1e6, 1)
            time.sleep(0.002)
        return None


def latency_summary(values: list[float | None], **extra: object) -> dict[str, Any]:
    ok = sorted(v for v in values if v is not None)
    out: dict[str, Any] = {"n": len(ok), "missed": len(values) - len(ok)}
    if ok:
        out.update(
            p50=round(statistics.median(ok), 1),
            p90=round(ok[min(len(ok) - 1, int(0.9 * len(ok)))], 1),
            max=ok[-1],
        )
    out.update(extra, raw=values)
    return out


class FocusLost(Exception):
    pass


class Bench:
    def __init__(self, args: argparse.Namespace, scratch: Scratch, rex: Rex) -> None:
        self.args, self.scratch, self.rex = args, scratch, rex
        self.launcher: Path = args.launcher
        self.launched: list[subprocess.Popen[bytes]] = []
        self.writers: list[subprocess.Popen[bytes]] = []
        self.output = niri_output() if has_niri() else None
        self.extent: tuple[int, int] | None = None
        self.count = 0
        self.big = scratch.home / "big.txt"
        self.streams = {p: scratch.home / f"stream-{p}.log" for p in PANES}
        self.me = [sys.executable, str(Path(__file__).resolve())]
        self.screenshot: Path | None = None

    # The app

    def stop_app(self) -> None:
        subprocess.run([str(self.launcher), "--stop"], env=self.scratch.env, capture_output=True)
        # A launcher stops its prefix's bridge once its app has exited; let it
        # finish first, or it could stop the next start's bridge.
        for proc in self.launched:
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.launched.clear()
        pattern = r"rexapp\.exe|rex-bridge|wineserver|winedevice|services\.exe"
        for _ in range(300):
            if not self.scratch.pids(pattern):
                return
            time.sleep(0.1)
        fail("the scratch Wine didn't stop")

    def start_app(self, change: str, rect: str | None) -> tuple[int, PresentLog]:
        self.stop_app()
        (self.scratch.app / "config.ini").write_text(config_text(change))
        self.count += 1
        path = self.scratch.presents / f"{self.count:03d}.log"
        path.unlink(missing_ok=True)
        env = {
            **self.scratch.env,
            "VK_ADD_LAYER_PATH": os.environ["REX_BENCH_LAYER"],
            "VK_INSTANCE_LAYERS": "VK_LAYER_REXBENCH_presentlog",
            "PRESENT_LOG": str(path),
        }
        if rect:
            env["READBACK_RECT"] = rect
        app_log = (self.scratch.root / "app.log").open("ab")
        self.launched.append(
            subprocess.Popen(
                [str(self.launcher)],
                env=env,
                stdout=app_log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        )
        # The first start prepares the prefix, which takes a while.
        pid = 0
        for _ in range(1800):
            if pids := self.scratch.pids(r"rexapp\.exe"):
                pid = pids[0]
                break
            if self.launched[-1].poll() is not None:
                fail(f"the launcher exited; see {self.scratch.root / 'app.log'}")
            time.sleep(0.1)
        if not pid:
            fail("the app didn't start")
        presents = PresentLog(path)
        self.fullscreen(pid, presents)
        time.sleep(SETTLE)
        self.layout()
        self.clear_all()
        if self.screenshot and not self.screenshot.exists():
            output = ["-o", self.output["name"]] if self.output else []
            subprocess.run(["grim", *output, str(self.screenshot)])
        return pid, presents

    def fullscreen(self, pid: int, presents: PresentLog) -> None:
        if self.args.no_fullscreen:
            return
        if not self.output:
            input("rex-bench: fullscreen the Rex window, then press Enter ")
        else:
            window = None
            for _ in range(300):
                if window := niri_window(pid):
                    break
                time.sleep(0.1)
            if not window:
                fail("the app's window didn't appear")
            # fullscreen-window toggles: skip a window that already fills the
            # output (e.g. through a window rule).
            size = (window.get("layout") or {}).get("window_size")
            if size != self.output["logical"]:
                run(["niri", "msg", "action", "fullscreen-window", "--id", str(window["id"])])
            time.sleep(2)
        presents.update()
        self.extent = presents.extent
        if self.output and presents.extent:
            want = (self.output["width"], self.output["height"])
            if presents.extent != want:
                log(f"warning: the app draws {presents.extent}, the output is {want}")

    def layout(self) -> None:
        """Four labeled panes (2x2), three with static text; kept by the
        server across starts."""
        if set(PANES) <= self.rex.labels():
            return
        self.rex("block", "rename", "main")
        for label, anchor, direction in (
            ("right", "main", "right"),
            ("below", "main", "below"),
            ("corner", "right", "below"),
        ):
            self.rex("split", "-b", anchor, "--split", direction, "--focus=false", "--label", label)
            time.sleep(1.5)
        if not set(PANES) <= self.rex.labels():
            fail(f"couldn't set up the panes; the session has {sorted(self.rex.labels())}")
        self.rex("focus", "main")

    def static_text(self) -> None:
        fox = "the quick brown fox jumps over the lazy dog"
        self.rex.send("right", f"clear; seq -w 1 400 | sed 's/$/ {fox}/'", submit=True)
        self.rex.send("below", "clear; seq 1 2000 | paste - - - - - - - -", submit=True)
        self.rex.send("corner", "clear; seq 1000 7 9000 | paste - - - - - -", submit=True)

    def clear_all(self) -> None:
        for w in self.writers:
            w.kill()
            w.wait()
        self.writers.clear()
        for pane in PANES:
            self.rex.send(pane, "\x03")
        time.sleep(0.5)
        for pane in PANES:  # less, if one is still open
            self.rex.send(pane, "q")
        time.sleep(0.3)
        for pane in PANES:
            self.rex.send(pane, "\x15")
            self.rex.send(pane, "clear", submit=True)
        time.sleep(0.5)
        self.static_text()
        self.rex("focus", "main")
        time.sleep(2)

    # Workloads

    def sim(self, pane: str, *args: str) -> None:
        self.rex.send(pane, f"clear; {shlex.join([*self.me, 'sim', *args])}", submit=True)

    def grow(self, pane: str, rate: int) -> None:
        path = self.streams[pane]
        path.write_text("")
        self.writers.append(subprocess.Popen([*self.me, "sim", "lines", str(path), str(rate)]))
        self.rex.send(pane, f"clear; less +F {shlex.quote(str(path))}", submit=True)

    def start_workload(self, scenario: str) -> None:
        if scenario in ("agent", "busy"):
            self.sim("right", "agent")
        if scenario in ("build", "busy"):
            self.sim("below", "build")
        if scenario == "busy":
            self.grow("corner", 200)
        if scenario == "pager":
            if not self.big.exists():
                self.big.write_text("".join(big_line(i) for i in range(50000)))
            self.rex.send("main", f"clear; less -S {shlex.quote(str(self.big))}", submit=True)
        if scenario == "flood":
            loop = "i=0; while :; do echo line $i; i=$((i+1)); done"
            self.rex.send("below", f"clear; {loop}", submit=True)
        if scenario == "pagers":
            for pane in PANES:
                self.grow(pane, 200)
        time.sleep(3)

    # Measurements

    def cpu_pass(self, change: str) -> dict[str, Any]:
        pid, presents = self.start_app(change, None)
        out: dict[str, Any] = {}
        for scenario in self.args.scenarios:
            self.start_workload(scenario)
            typer = None
            if scenario == "typing":
                typer = threading.Thread(target=self.type_slowly, args=(self.args.window,))
                typer.start()
            if scenario == "pager":
                typer = threading.Thread(target=self.page_slowly, args=(self.args.window,))
                typer.start()
            t0 = time.monotonic()
            cpu = sample_cpu(pid, self.args.window)
            out[scenario] = {"cpu": round(cpu, 1), **presents.frames(t0, time.monotonic())}
            if typer:
                typer.join()
            log(f"  {scenario}: {json.dumps(out[scenario])}")
            self.clear_all()
        return out

    def type_slowly(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.rex.send("main", "x")
            time.sleep(0.1)
        self.rex.send("main", "\x15")

    def page_slowly(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.rex.send("main", " ")
            time.sleep(0.1)

    def latency_pass(self, change: str) -> dict[str, Any]:
        rect = self.args.rect or self.default_rect()
        pid, presents = self.start_app(change, rect)
        presents.update()
        if presents.notes:
            log(f"warning: the layer says: {'; '.join(presents.notes)}")
        keyboard = self.args.keyboard
        out: dict[str, Any] = {"rect": rect}
        for scenario in [s for s in self.args.scenarios if s in LATENCY]:
            self.start_workload(scenario)
            vias = ["rex"] + (["keyboard"] if keyboard and LATENCY[scenario] else [])
            for via in vias:
                try:
                    if scenario == "pager":
                        for key, name in (("j", "j"), (" ", "space")):
                            res = self.keys(pid, presents, via, key)
                            out[f"{scenario} {name} {via}"] = res
                    else:
                        out[f"{scenario} {via}"] = self.typing(pid, presents, via)
                except FocusLost as e:
                    log(f"keyboard probes stopped: {e}")
                    out["keyboard error"] = str(e)
                    keyboard = False
            for key, res in out.items():
                if key.startswith(f"{scenario} "):
                    shown = {k: v for k, v in res.items() if k != "raw"}
                    log(f"  {key}: {json.dumps(shown)}")
            self.clear_all()
        return out

    def default_rect(self) -> str:
        """The top of main (the top-left pane), where typed text shows after
        `clear`."""
        if self.output and self.output["width"]:
            width, height = self.output["width"], self.output["height"]
            scale = self.output["scale"] or 1
        elif self.extent:
            (width, height), scale = self.extent, 1
        else:
            fail("can't tell the window's size; give --rect")
        x, y = round(12 * scale), round(80 * scale)
        return f"{x},{y},{width // 2 - 2 * x - round(36 * scale)},{height // 8}"

    def press(self, pid: int, via: str, key: str) -> Callable[[], None]:
        if via == "rex":
            return lambda: self.rex.send("main", key)
        self.check_focus(pid)

        def wtype() -> None:
            subprocess.run(["wtype", key], check=True)

        return wtype

    def check_focus(self, pid: int) -> None:
        """Before every key: the focused window must be the scratch app's."""
        for attempt in range(2):
            focused = niri("focused-window")
            if isinstance(focused, dict) and focused.get("pid") == pid:
                if self.scratch.is_scratch(pid):
                    return
                break
            window = niri_window(pid)
            if attempt or not window or not self.scratch.is_scratch(pid):
                break
            run(["niri", "msg", "action", "focus-window", "--id", str(window["id"])])
            time.sleep(0.3)
        raise FocusLost("the scratch app's window lost focus")

    def typing(self, pid: int, presents: PresentLog, via: str) -> dict[str, Any]:
        rnd = random.Random(7)
        res: list[float | None] = []
        for i in range(self.args.probes):
            if i % 20 == 0:
                # A fresh line, and an unmeasured first key: a one-character
                # line can look like an earlier frame.
                self.rex.send("main", "\x15")
                time.sleep(1.2)
                self.rex.send("main", "x")
                time.sleep(0.3)
            res.append(presents.probe(self.press(pid, via, rnd.choice(KEYS))))
            time.sleep(0.25)
        self.rex.send("main", "\x15")
        time.sleep(0.5)
        return latency_summary(res, via=via)

    def keys(self, pid: int, presents: PresentLog, via: str, key: str) -> dict[str, Any]:
        res = []
        for _ in range(self.args.probes):
            res.append(presents.probe(self.press(pid, via, key)))
            time.sleep(0.3)
        return latency_summary(res, via=via)


def big_line(i: int) -> str:
    return f"{i:6d}  let value_{i} = render(frame_{i % 97}, latency = {i * 37 % 1000}); // ok\n"


# Simulated output, run in the panes (`rex_bench.py sim …`)


def sim_agent() -> None:
    """Agent-like output: ~60 words/s of colored markdown-ish text in bursts,
    and a status line redrawn in place at 10 Hz."""
    text = (
        "the a function returns value config build error test file module update render "
        "frame latency present swapchain terminal block window session server client input "
        "output async await struct impl trait vector buffer queue thread lock mutex channel"
    )
    words = text.split(" ")
    spin = "|/-\\"
    rnd = random.Random(1)
    out = sys.stdout
    start = time.monotonic()
    tokens, k, line = 0, 0, []
    burst_until, pause_until, next_token = start + rnd.uniform(1, 3), 0.0, start
    while True:
        now = time.monotonic()
        k += 1
        if now < pause_until:
            next_token = now
        elif now >= burst_until:
            pause_until = now + rnd.uniform(0.5, 2.0)
            burst_until = pause_until + rnd.uniform(1, 4)
        else:
            while next_token <= now:
                next_token += 1 / 60
                tokens += 1
                word, r = rnd.choice(words), rnd.random()
                if r < 0.08:
                    word = f"\x1b[1m**{word}**\x1b[0m"
                elif r < 0.16:
                    word = f"\x1b[33m`{word}_{tokens}`\x1b[0m"
                line.append(word)
                if len(line) > rnd.randint(8, 16):
                    head = rnd.choice(["", "", "", "- ", "  - ", "\x1b[1;35m## \x1b[0m"])
                    out.write(f"\r\x1b[2K{head}{' '.join(line)} \x1b[2m[{tokens}]\x1b[0m\n")
                    line = []
        elapsed = time.monotonic() - start
        out.write(
            f"\r\x1b[2K\x1b[36m{spin[k % len(spin)]}\x1b[0m Working "
            f"\x1b[2m({elapsed:6.1f}s, {tokens} tokens)\x1b[0m"
        )
        out.flush()
        time.sleep(0.1)


def sim_build() -> None:
    """A build log: long colored lines, 500/s for half a second, then a pause."""
    rnd = random.Random(2)
    packages = ["libfoo", "libbar", "frontend", "backend", "tests", "docs"]
    phases = ["building", "compiling", "linking", "installing", "checking"]
    n = 0
    while True:
        start = time.monotonic()
        for _ in range(25):
            t = time.monotonic()
            chunk = []
            for _ in range(10):
                n += 1
                part = rnd.choice(["core", "gpu", "ui", "net"])
                src = f"src/{part}/file_{rnd.randint(0, 9999):04d}"
                warn = " \x1b[33mwarning: unused variable\x1b[0m" if rnd.random() < 0.05 else ""
                chunk.append(
                    f"\x1b[34m{rnd.choice(packages)}\x1b[0m> \x1b[1m{rnd.choice(phases)}\x1b[0m "
                    f"[{n:07d}] cc -O2 -fPIC -Wall -I/opt/{rnd.getrandbits(64):016x}/include "
                    f"-c {src}.c -o build/{src[4:]}.o{warn}"
                )
            sys.stdout.write("\n".join(chunk) + "\n")
            sys.stdout.flush()
            time.sleep(max(0.0, 0.02 - (time.monotonic() - t)))
        time.sleep(max(0.0, 1.0 - (time.monotonic() - start)))


def sim_lines(path: str, rate: int) -> None:
    """Appends rate unique lines per second to path, in 20 batches."""
    batch, i = max(1, rate // 20), 0
    with open(path, "a", buffering=1) as f:
        while True:
            t = time.monotonic()
            f.write(
                "".join(
                    f"{time.time():.3f} line {i + k:09d} the quick brown fox jumps over the dog\n"
                    for k in range(batch)
                )
            )
            i += batch
            time.sleep(max(0.0, 0.05 - (time.monotonic() - t)))


# System information


def system_info(launcher: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"kernel": platform.release()}
    with contextlib.suppress(OSError):
        os_release = Path("/etc/os-release").read_text()
        if match := re.search(r'^PRETTY_NAME="?([^"\n]*)', os_release, re.M):
            info["distro"] = match[1]
    with contextlib.suppress(OSError):
        if match := re.search(r"^model name\s*:\s*(.*)$", Path("/proc/cpuinfo").read_text(), re.M):
            info["cpu"] = match[1].strip()
    if out := run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]):
        info["gpu"] = out.splitlines()[0]
    elif out := run(["vulkaninfo", "--summary"]):
        names = re.findall(r"deviceName\s*=\s*(.*)", out)
        drivers = re.findall(r"driverInfo\s*=\s*(.*)", out)
        info["gpu"] = ", ".join(f"{n} ({d})" for n, d in zip(names, drivers, strict=False))
    if has_niri():
        info["compositor"] = run(["niri", "--version"]) or "niri"
        info["output"] = niri_output()
    else:
        for var, name in (("SWAYSOCK", "sway"), ("HYPRLAND_INSTANCE_SIGNATURE", "Hyprland")):
            if os.environ.get(var):
                info["compositor"] = name
                break
        else:
            info["compositor"] = os.environ.get("XDG_CURRENT_DESKTOP", "unknown")
    try:
        script = launcher.resolve().read_text()
    except OSError:
        script = ""
    if match := re.search(r"/nix/store/[a-z0-9]{32}-rex-wine-app-([^/\s'\"]+)", script):
        info["rex_windows"] = match[1]
    if match := re.search(r"/nix/store/[a-z0-9]{32}-dxvk-([0-9.]+)", script):
        info["dxvk"] = match[1]
    if match := re.search(r"(/nix/store/[a-z0-9]{32}-wine[^/\s'\"]*)", script):
        info["wine"] = run([f"{match[1]}/bin/wine", "--version"]) or Path(match[1]).name[33:]
    info["flake"] = os.environ.get("REX_BENCH_FLAKE", "")
    return info


# Results


def write_results(path: Path, results: dict[str, Any]) -> None:
    path.with_suffix(".json").write_text(json.dumps(results, indent=1) + "\n")
    path.with_suffix(".md").write_text(markdown(results))


def markdown(results: dict[str, Any]) -> str:
    lines = ["# rex-bench results", ""]
    lines += ["| | |", "| --- | --- |"]
    for key, value in results["system"].items():
        if isinstance(value, dict):
            value = ", ".join(f"{k} {v}" for k, v in value.items())
        lines.append(f"| {key} | {value} |")
    s = results["settings"]
    lines += [
        "",
        f"{s['reps']} runs per configuration (in opposite orders), {s['window']} s per CPU "
        f"sample, {s['probes']} probes per latency measurement.",
    ]
    configs = list(results["configs"])
    cpu_runs = [r for r in results["runs"] if r["pass"] == "cpu"]
    if cpu_runs:
        lines += [
            "",
            "## CPU and frames",
            "",
            "CPU in % of one core, one value per run; fps and frame times (gaps between "
            "presents, ms) from the first run.",
        ]
        for scenario in s["scenarios"]:
            lines += ["", f"### {scenario}: {SCENARIOS[scenario]}", ""]
            lines += ["| Config | CPU | fps | p50 | p95 | p99 | max |", "| --- | " + "--- | " * 6]
            for config in configs:
                rs = [r["data"][scenario] for r in cpu_runs if r["config"] == config]
                if rs:
                    cpu = " / ".join(str(r["cpu"]) for r in rs)
                    f = rs[0]
                    lines.append(
                        f"| {config} | {cpu} | {f['fps']} | {f['p50']} | {f['p95']} | "
                        f"{f['p99']} | {f['max']} |"
                    )
    lat_runs = [r for r in results["runs"] if r["pass"] == "latency"]
    keys = sorted({k for r in lat_runs for k, v in r["data"].items() if isinstance(v, dict)})
    if keys:
        lines += [
            "",
            "## Latency",
            "",
            "ms from the key to the first presented frame that shows it, all runs pooled: "
            "median / 90th percentile / max (n, missed). `rex` is `rex send` (includes "
            "starting the `rex` command); `keyboard` is wtype (includes wtype itself).",
            "",
            "| Measurement | " + " | ".join(configs) + " |",
            "| --- | " + "--- | " * len(configs),
        ]
        for key in keys:
            cells = []
            for config in configs:
                raw = [
                    v
                    for r in lat_runs
                    if r["config"] == config and key in r["data"]
                    for v in r["data"][key]["raw"]
                ]
                p = latency_summary(raw)
                cells.append(
                    f"{p['p50']} / {p['p90']} / {p['max']} ({p['n']}, {p['missed']})"
                    if p["n"]
                    else "-"
                )
            lines.append(f"| {key} | " + " | ".join(cells) + " |")
    lines += ["", "## Configurations", ""]
    for config, text in results["configs"].items():
        lines += [f"`{config}`:", "", "```ini", text.rstrip(), "```", ""]
    return "\n".join(lines).rstrip() + "\n"


# Main


def parse_args() -> argparse.Namespace:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    p = argparse.ArgumentParser(
        prog="rex-bench",
        description="Measures Rex for Windows' CPU use, frames and key-to-screen latency "
        "under rex-wine, with a private Rex server and a scratch app. It uses your screen; "
        "see bench/README.md.",
        epilog="Configurations: "
        + ", ".join(PRESETS)
        + ". Scenarios: "
        + "; ".join(f"{k}: {v}" for k, v in SCENARIOS.items())
        + ".",
    )
    p.add_argument(
        "configs",
        nargs="*",
        metavar="CONFIG",
        help="configurations to compare: a preset name, or NAME=FILE with config.ini text "
        "applied on top of the baseline (default: baseline vsync-on)",
    )
    p.add_argument("--scenarios", default=",".join(SCENARIOS), help="comma-separated")
    p.add_argument("--reps", type=int, default=2, help="runs per configuration (default 2)")
    p.add_argument("--window", type=float, default=WINDOW, help="seconds per CPU sample")
    p.add_argument("--probes", type=int, default=PROBES, help="probes per latency measurement")
    p.add_argument("--no-cpu", action="store_true", help="skip CPU and frame measurements")
    p.add_argument("--no-latency", action="store_true", help="skip latency measurements")
    p.add_argument(
        "--keyboard",
        action="store_true",
        help="also measure latency through the real keyboard path (wtype; niri only). It "
        "types into the app's window while it has focus: don't use the computer meanwhile",
    )
    p.add_argument("--rect", help="the frame region to hash for latency, x,y,w,h in pixels")
    p.add_argument("--no-fullscreen", action="store_true", help="measure the window as it opens")
    p.add_argument("--screenshot", action="store_true", help="save a grim screenshot (local)")
    p.add_argument("--launcher", type=Path, help="a scratch rex-wine (built if not given)")
    p.add_argument(
        "--flake",
        default=os.environ.get("REX_BENCH_FLAKE", "."),
        help="the flake to build the scratch launcher from (default: this one)",
    )
    p.add_argument("--rex", default=shutil.which("rex"), help="the rex command (default: PATH)")
    p.add_argument(
        "--scratch",
        type=Path,
        default=cache / "rex-bench",
        help="the scratch directory (default: ~/.cache/rex-bench)",
    )
    p.add_argument("--out", type=Path, help="where to write results (default: a new folder)")
    p.add_argument("--yes", action="store_true", help="don't ask before starting")
    p.add_argument(
        "--cleanup", action="store_true", help="stop a scratch app and server left running"
    )
    args = p.parse_args()
    args.scenarios = [s for s in args.scenarios.split(",") if s]
    if unknown := [s for s in args.scenarios if s not in SCENARIOS]:
        p.error(f"unknown scenarios: {', '.join(unknown)}")
    if not args.rex:
        p.error("no rex command on PATH; give --rex")
    if args.reps < 1 or args.probes < 1:
        p.error("--reps and --probes must be at least 1")
    if args.keyboard and not has_niri():
        p.error("--keyboard needs niri, to check that the scratch app has focus before each key")
    if args.keyboard and not shutil.which("wtype"):
        p.error("--keyboard needs wtype")
    return args


def configurations(specs: list[str]) -> dict[str, str]:
    configs = {}
    for spec in specs or ["baseline", "vsync-on"]:
        if spec in PRESETS:
            configs[spec] = PRESETS[spec]
        elif "=" in spec:
            name, file = spec.split("=", 1)
            text = Path(file).read_text()
            parse_ini(text)
            configs[name] = text
        else:
            fail(
                f"unknown configuration {spec!r}: use a preset ({', '.join(PRESETS)}) or NAME=FILE"
            )
    return configs


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "sim":
        kind = sys.argv[2]
        if kind == "agent":
            sim_agent()
        elif kind == "build":
            sim_build()
        elif kind == "lines":
            sim_lines(sys.argv[3], int(sys.argv[4]))
        return
    if "REX_BENCH_LAYER" not in os.environ:
        fail("run it with `nix run .#bench`, which provides the Vulkan layer")
    args = parse_args()
    scratch = Scratch(args.scratch)
    rex = Rex(args.rex, scratch)
    real_data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if scratch.data in (real_data / "rex-wine", real_data):
        fail("the scratch directory can't be your own rex-wine folder")
    if args.cleanup:
        if args.launcher:
            check_launcher(args.launcher, scratch)
            subprocess.run([str(args.launcher), "--stop"], env=scratch.env)
        else:
            for pid in scratch.pids(r"wineserver"):
                os.kill(pid, 15)
        if socket_alive(scratch.socket):
            rex("server", "stop", check=False)
        return
    configs = configurations(args.configs)

    print(
        f"rex-bench will start a private Rex server and a scratch Rex for Windows in "
        f"{scratch.root},\nfullscreen on your screen, {len(configs)} configuration(s) x "
        f"{args.reps} run(s): {', '.join(configs)}.\nIt takes a few minutes per run; "
        "don't use the computer meanwhile."
        + (
            "\n--keyboard: it TYPES REAL KEYS into the app's window (checking its focus "
            "before each key). Step away."
            if args.keyboard
            else ""
        ),
        file=sys.stderr,
    )
    if not args.yes:
        input("Press Enter to start, Ctrl-C to cancel. ")

    scratch.create()
    if args.launcher:
        check_launcher(args.launcher, scratch)
    else:
        args.launcher = build_launcher(args.flake, scratch)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = args.out or Path(f"rex-bench-{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {
        "tool": "rex-bench 1",
        "date": stamp,
        "system": system_info(args.launcher),
        "settings": {
            "scenarios": args.scenarios,
            "reps": args.reps,
            "window": args.window,
            "probes": args.probes,
            "keyboard": args.keyboard,
        },
        "configs": {name: config_text(change) for name, change in configs.items()},
        "runs": [],
    }
    server = start_server(rex, scratch)
    bench = Bench(args, scratch, rex)
    if args.screenshot:
        bench.screenshot = out_dir / "screenshot.png"
    try:
        names = list(configs)
        for rep in range(args.reps):
            for name in names if rep % 2 == 0 else names[::-1]:
                for kind in ("cpu", "latency"):
                    if (kind == "cpu" and args.no_cpu) or (kind == "latency" and args.no_latency):
                        continue
                    log(f"{name}, run {rep + 1}: {kind}")
                    if kind == "cpu":
                        data = bench.cpu_pass(configs[name])
                    else:
                        data = bench.latency_pass(configs[name])
                    results["runs"].append(
                        {"config": name, "rep": rep + 1, "pass": kind, "data": data}
                    )
                    write_results(out_dir / "results", results)
    except KeyboardInterrupt:
        log("interrupted; the results so far are saved")
    finally:
        bench.stop_app()
        server.terminate()
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:
            server.kill()
        for w in bench.writers:
            w.kill()
    write_results(out_dir / "results", results)
    log(f"results in {out_dir}/results.md and results.json")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
