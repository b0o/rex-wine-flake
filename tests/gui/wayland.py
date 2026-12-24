"""A virtual mouse and keyboard for a wlroots compositor.

Speaks the few Wayland requests it needs itself. The devices exist for as
long as the connection, like real ones: tools such as wtype add a keyboard for
each call, and lose the keys they send before the app has noticed it.
"""

import os
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

POINTER_MANAGER = "zwlr_virtual_pointer_manager_v1"
KEYBOARD_MANAGER = "zwp_virtual_keyboard_manager_v1"
BUTTON_LEFT = 0x110
VERTICAL, HORIZONTAL = 0, 1
WHEEL, FINGER = 0, 1
# evdev codes, and the modifiers' bits in the xkb state.
KEYS = {
    "a": 30, "c": 46, "k": 37, "t": 20, "v": 47,
    "enter": 28, "escape": 1, "ctrl": 29, "shift": 42, "alt": 56,
}  # fmt: skip
MODIFIERS = {"shift": 1, "ctrl": 4, "alt": 8}

DISPLAY = 1


def string(text: str) -> bytes:
    data = text.encode() + b"\0"
    return struct.pack("<I", len(data)) + data + b"\0" * (-len(data) % 4)


def now() -> int:
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class Input:
    def __init__(self, display: Path, width: int, height: int) -> None:
        self.size = (width, height)
        self.position = (width / 2, height / 2)
        self.buffer = b""
        self.last_id = DISPLAY
        self.globals: dict[str, int] = {}
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(10)
        self.socket.connect(str(display))
        self.registry = self._new_id()
        self._request(DISPLAY, 1, struct.pack("<I", self.registry))
        self._sync()
        seat = self._bind("wl_seat")
        pointers = self._bind(POINTER_MANAGER)
        keyboards = self._bind(KEYBOARD_MANAGER)
        self.pointer = self._new_id()
        self._request(pointers, 0, struct.pack("<II", seat, self.pointer))
        self.keyboard = self._new_id()
        self._request(keyboards, 0, struct.pack("<II", seat, self.keyboard))
        self._keymap()
        self.move(*self.position)

    def close(self) -> None:
        self.socket.close()

    def _request(self, target: int, opcode: int, body: bytes = b"") -> None:
        self.socket.sendall(struct.pack("<II", target, (8 + len(body)) << 16 | opcode) + body)

    def _new_id(self) -> int:
        """The next object's ID: the compositor requires them in order."""
        self.last_id += 1
        return self.last_id

    def _bind(self, interface: str) -> int:
        if interface not in self.globals:
            raise RuntimeError(f"the compositor has no {interface}")
        body = struct.pack("<I", self.globals[interface]) + string(interface)
        new_id = self._new_id()
        self._request(self.registry, 0, body + struct.pack("<II", 1, new_id))
        return new_id

    def _sync(self) -> None:
        """Wait until the compositor has handled every request so far."""
        callback = self._new_id()
        self._request(DISPLAY, 0, struct.pack("<I", callback))
        while True:
            while len(self.buffer) < 8 or len(self.buffer) < self._length():
                data = self.socket.recv(65536)
                if not data:
                    raise RuntimeError("the compositor closed the connection")
                self.buffer += data
            target, word = struct.unpack_from("<II", self.buffer)
            body, self.buffer = self.buffer[8 : word >> 16], self.buffer[word >> 16 :]
            if target == callback:
                return
            if target == DISPLAY and word & 0xFFFF == 0:
                raise RuntimeError(f"Wayland error: {body[12:].rstrip(bytes(1)).decode()}")
            if target == self.registry and word & 0xFFFF == 0:
                name, length = struct.unpack_from("<II", body)
                self.globals[body[8 : 8 + length - 1].decode()] = name

    def _length(self) -> int:
        return struct.unpack_from("<I", self.buffer, 4)[0] >> 16

    def _keymap(self) -> None:
        keymap = subprocess.run(
            ["xkbcli", "compile-keymap", "--layout", "us"], check=True, capture_output=True
        ).stdout
        with tempfile.TemporaryFile() as file:
            file.write(keymap + b"\0")
            file.flush()
            body = struct.pack("<II", 1, len(keymap) + 1)
            header = struct.pack("<II", self.keyboard, (8 + len(body)) << 16)
            socket.send_fds(self.socket, [header + body], [file.fileno()])
            self._sync()

    # Mouse

    def move(self, x: float, y: float) -> None:
        self.position = (x, y)
        self._request(self.pointer, 1, struct.pack("<IIIII", now(), int(x), int(y), *self.size))
        self._request(self.pointer, 4)
        self._sync()

    def glide(self, x: float, y: float, steps: int = 25) -> None:
        """Move there the way a hand does: apps ignore jumps when dragging."""
        x0, y0 = self.position
        for i in range(1, steps + 1):
            self.move(x0 + (x - x0) * i / steps, y0 + (y - y0) * i / steps)
            time.sleep(0.016)

    def button(self, pressed: bool) -> None:
        self._request(self.pointer, 2, struct.pack("<III", now(), BUTTON_LEFT, pressed))
        self._request(self.pointer, 4)
        self._sync()
        time.sleep(0.1)

    def click(self, x: float, y: float) -> None:
        self.move(x, y)
        time.sleep(0.2)
        self.button(True)
        self.button(False)

    def wheel(self, steps: int) -> None:
        """Turn the wheel; down is positive."""
        for _ in range(abs(steps)):
            step = 1 if steps > 0 else -1
            self._request(self.pointer, 5, struct.pack("<I", WHEEL))
            # A step is 15 units, in 24.8 fixed point.
            body = struct.pack("<IIii", now(), VERTICAL, step * 15 * 256, step)
            self._request(self.pointer, 7, body)
            self._request(self.pointer, 4)
            self._sync()
            time.sleep(0.03)

    def swipe(self, distance: float, events: int, axis: int = VERTICAL) -> None:
        """Scroll with two fingers on a touchpad; down and right are positive."""
        for _ in range(events):
            self._request(self.pointer, 5, struct.pack("<I", FINGER))
            value = round(distance / events * 256)
            self._request(self.pointer, 3, struct.pack("<IIi", now(), axis, value))
            self._request(self.pointer, 4)
            self._sync()
            time.sleep(0.016)
        self._request(self.pointer, 5, struct.pack("<I", FINGER))
        self._request(self.pointer, 6, struct.pack("<II", now(), axis))
        self._request(self.pointer, 4)
        self._sync()

    # Keyboard

    def press(self, combination: str) -> None:
        """Press and release keys together, such as "ctrl+shift+v"."""
        keys = combination.split("+")
        held = 0
        for key in keys:
            held |= MODIFIERS.get(key, 0)
            self._key(key, True, held)
        for key in reversed(keys):
            held &= ~MODIFIERS.get(key, 0)
            self._key(key, False, held)

    def _key(self, key: str, pressed: bool, held: int) -> None:
        self._request(self.keyboard, 1, struct.pack("<III", now(), KEYS[key], pressed))
        self._request(self.keyboard, 2, struct.pack("<IIII", held, 0, 0, 0))
        self._sync()
        time.sleep(0.03)


def socket_in(runtime: Path) -> Path | None:
    """The compositor's socket in its XDG_RUNTIME_DIR, once there is one."""
    found = [p for p in runtime.glob("wayland-*") if p.suffix != ".lock" and os.path.exists(p)]
    return found[0] if found else None
