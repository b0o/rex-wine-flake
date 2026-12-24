"""GUI tests. Each docstring's first line is the test's title in CI's comment."""

import json
import os
import re
import time
from pathlib import Path

import pytest
from harness import HEIGHT, WIDTH, App, Desktop, Session, wait_for
from PIL import Image

# A color nothing else on the screen has.
MAGENTA = (201, 17, 143)
# As on a system without drivers for programs from Nix, whatever this one has.
NO_DRIVERS = ["VK_DRIVER_FILES=/nonexistent"]


def count(image: Image.Image, color: tuple[int, int, int], tolerance: int = 2) -> int:
    """How many pixels have this color."""
    colors = image.getcolors(image.width * image.height) or []
    return sum(
        n for n, pixel in colors
        if isinstance(pixel, tuple)
        and all(abs(a - b) <= tolerance for a, b in zip(pixel, color, strict=True))
    )  # fmt: skip


def test_starts(app: App) -> None:
    """Starts and connects as the pinned build"""
    info = app.client()
    assert info
    assert info["version"] == os.environ["REX_GUI_VERSION"]


def test_settings_known(app: App) -> None:
    """Knows every setting rex-wine passes"""
    forced = json.loads(Path(os.environ["REX_GUI_FORCED"]).read_text())
    unknown = set(re.findall(r'unknown setting "([\w.]+)"', app.log_text()))
    # Kept for older builds only.
    assert unknown <= set(forced["updaterOlderBuilds"])


def test_draws_colors(session: Session, tmp_path: Path) -> None:
    """Draws a terminal's colors exactly"""
    r, g, b = MAGENTA
    session.submit(
        session.first,
        f"clear; for i in {{1..10}}; do printf '\\e[48;2;{r};{g};{b}m%40s\\e[0m\\n'; done",
    )
    # 400 cells; even a tiny font has 50 pixels in each.
    wait_for(
        "the colored block on the screen",
        lambda: count(session.desktop.screenshot(tmp_path / "s.png"), MAGENTA) > 400 * 50,
    )


def test_draws_text(session: Session, tmp_path: Path) -> None:
    """Draws text (it has fonts)"""
    r, g, b = MAGENTA
    session.submit(
        session.first,
        f"clear; for i in {{1..10}}; do printf '\\e[38;2;{r};{g};{b}m%s\\e[0m\\n' "
        "MMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMM; done",
    )
    # Antialiasing blends most of a letter's edges, so only count its core.
    wait_for(
        "colored letters on the screen",
        lambda: count(session.desktop.screenshot(tmp_path / "s.png"), MAGENTA, 8) > 400 * 5,
    )


def test_new_tab_and_split(session: Session) -> None:
    """Opens a tab and splits it"""
    second = session.new_tab()
    third = session.split_right()
    session.expect_layout([session.first], [second, third])


@pytest.mark.parametrize("keys", ["ctrl+v", "ctrl+shift+v"])
def test_paste(session: Session, keys: str) -> None:
    """Pastes with the keyboard"""
    session.submit(session.first, "clear; cat -v")
    time.sleep(0.5)
    session.desktop.copy(f"pasted with {keys}")
    session.app.input.press(keys)
    session.expect_text(session.first, f"pasted with {keys}")


def test_control_keys(session: Session) -> None:
    """Sends Ctrl+letter to the program"""
    session.submit(session.first, "clear; cat -v")
    time.sleep(0.5)
    session.app.input.press("ctrl+a")
    session.app.input.press("ctrl+k")
    session.expect_text(session.first, "^A^K")


def test_touchpad(session: Session, tmp_path: Path) -> None:
    """Scrolls with a touchpad like with a wheel"""
    app = session.app

    def shown() -> Image.Image:
        # The start of the lines, without the scroll bar and popups, which fade.
        return session.desktop.screenshot(tmp_path / "s.png").crop((0, 100, WIDTH // 3, HEIGHT))

    session.submit(session.first, "clear; printf '\\e[?25l'; seq 500; echo do''ne")
    session.expect_text(session.first, "done")
    app.input.move(WIDTH / 2, HEIGHT / 2)
    time.sleep(1)
    bottom = shown()
    app.input.wheel(-2)
    time.sleep(1.5)
    scrolled = shown()
    assert scrolled != bottom
    app.input.wheel(2)
    wait_for("the wheel to scroll back", lambda: shown() == bottom)
    # As far as two steps, slowly: each event is a small part of one.
    app.input.swipe(-30, 30)
    wait_for("the touchpad to scroll as far", lambda: shown() == scrolled)
    app.input.swipe(30, 30)
    wait_for("the touchpad to scroll back", lambda: shown() == bottom)


def test_click_tab(session: Session) -> None:
    """Switches tabs with the mouse"""
    session.new_tab()
    session.expect_layout(*[[b] for b in session.blocks()])
    session.app.input.click(*session.app.tabs()[0].center)
    header = f"Pane__icon_{session.first}"
    wait_for("the first tab", lambda: any(e.name == header for e in session.app.elements()))


def test_drag_pane_to_tab(session: Session) -> None:
    """Drags a pane into another tab"""
    app = session.app
    second = session.new_tab()
    third = session.split_right()
    session.expect_layout([session.first], [second, third])
    # Holding it over the tab switches to that tab.
    app.input.move(*app.pane_header(third).center)
    start = app.pane_header(third).center
    app.input.button(True)
    try:
        app.input.glide(start[0] + 15, start[1] + 15, 5)
        app.input.glide(*app.tabs()[0].center)
        header = f"Pane__icon_{session.first}"
        wait_for("the tab to open", lambda: any(e.name == header for e in app.elements()))
        app.input.glide(WIDTH * 0.8, HEIGHT / 2)
        time.sleep(0.5)
    finally:
        app.input.button(False)
    session.expect_layout([session.first, third], [second])


def test_drag_pane_between_tabs(session: Session) -> None:
    """Drags a pane between tabs, into its own tab"""
    app = session.app
    second = session.new_tab()
    third = session.split_right()
    session.expect_layout([session.first], [second, third])
    left, right = app.tabs()
    app.drag(app.pane_header(third).center, ((left.right + right.x) / 2, left.center[1]))
    session.expect_layout([session.first], [third], [second])


def test_reorder_tabs(session: Session) -> None:
    """Drags a tab past another"""
    app = session.app
    second = session.new_tab()
    session.expect_layout([session.first], [second])
    left, right = app.tabs()
    app.drag(left.center, (right.center[0] + 20, right.center[1]))
    session.expect_layout([second], [session.first])


def test_resize(session: Session) -> None:
    """Follows the window's size"""
    app = session.app

    def width() -> int:
        return app.elements()[0].width

    try:
        session.desktop.sway("output HEADLESS-1 resolution 1100x700")
        wait_for("the app to shrink", lambda: width() == 1100)
    finally:
        session.desktop.sway(f"output HEADLESS-1 resolution {WIDTH}x{HEIGHT}")
    wait_for("the app to grow back", lambda: width() == WIDTH)


def test_scale(app: App) -> None:
    """Follows the monitor's scale"""

    def tab_height(scale: float) -> int:
        if app.running():
            assert app.close() == 0
        app.desktop.sway(f"output HEADLESS-1 scale {scale}")
        app.start()
        Session(app)
        return wait_for("a tab", app.tabs)[0].height

    try:
        normal = tab_height(1)
        for scale in (1.5, 2):
            assert tab_height(scale) == pytest.approx(normal * scale, abs=1.5)
    finally:
        app.desktop.sway("output HEADLESS-1 scale 1")
    # And back.
    assert tab_height(1) == normal


def test_flood(session: Session) -> None:
    """Survives 200,000 lines of output"""
    session.submit(session.first, "clear; seq 200000; echo flood do''ne")
    session.expect_text(session.first, "flood done", 60)
    session.app.elements()


def test_close_and_restart(app: App) -> None:
    """Closes cleanly, and starts again"""
    assert app.close() == 0
    wait_for("Wine to exit", lambda: not app.desktop.processes(*App.WINE), 30)
    app.start()
    assert app.client()


def test_no_gpu_driver(desktop: Desktop) -> None:
    """Says what to do without a GPU driver"""
    result = desktop.run(
        "env", *NO_DRIVERS, "REX_WINE_DRIVER=wayland", os.environ["REX_GUI_LAUNCHER"], check=False
    )
    assert result.returncode == 1
    assert "#with-mesa" in result.stderr


def test_bundled_drivers(app: App) -> None:
    """Starts with its own GPU drivers when there are none"""
    assert app.close() == 0
    wait_for("Wine to exit", lambda: not app.desktop.processes(*App.WINE), 30)
    app.start("REX_GUI_LAUNCHER_MESA", **dict(v.split("=") for v in NO_DRIVERS))
    assert app.client()
