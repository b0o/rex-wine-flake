"""Fixtures: one desktop and app for the whole run, a new session per test."""

import json
import re
import shutil
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

# Show the values in the harness's failed assertions too.
pytest.register_assert_rewrite("harness")

from harness import App, Desktop, Session  # noqa: E402


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("rex-gui-test")
    group.addoption("--screenshots", type=Path, help="save each test's last screen here")
    group.addoption("--gpu", action="store_true", help="render on the GPU, not in software")
    group.addoption("--keep", action="store_true", help="keep the scratch directory (with logs)")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item) -> Any:
    report = yield
    if report.when == "call" or report.outcome != "passed":
        title = (getattr(item, "function", None).__doc__ or item.name).splitlines()[0]
        if match := re.search(r"\[(.+)\]$", item.name):
            title += f" ({match[1]})"
        item.config.stash.setdefault(RESULTS, {})[item.name] = {
            "title": title,
            "screenshot": screenshot_name(item.name),
            "outcome": report.outcome,
        }
    return report


def screenshot_name(test: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "-", test).strip("-") + ".png"


RESULTS = pytest.StashKey[dict[str, dict[str, str]]]()


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Write results.json next to the screenshots, for the pull request's comment."""
    folder: Path | None = session.config.getoption("--screenshots")
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
        results = list(session.config.stash.get(RESULTS, {}).values())
        (folder / "results.json").write_text(json.dumps(results, indent=2) + "\n")


@pytest.fixture(scope="session")
def desktop(request: pytest.FixtureRequest) -> Iterator[Desktop]:
    # Short: Unix socket paths have a length limit.
    root = Path(tempfile.mkdtemp(prefix="rex-gui-", dir="/tmp"))
    desktop = Desktop(root, gpu=request.config.getoption("--gpu"))
    try:
        desktop.start()
        yield desktop
    finally:
        desktop.stop()
        if request.config.getoption("--keep"):
            print(f"\nkept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(scope="session")
def shared_app(desktop: Desktop) -> App:
    app = App(desktop)
    app.start()
    return app


@pytest.fixture
def app(shared_app: App, request: pytest.FixtureRequest) -> Iterator[App]:
    """The running app; a test that closes or crashes it doesn't affect the next."""
    if not shared_app.running():
        shared_app.start()
    yield shared_app
    folder: Path | None = request.config.getoption("--screenshots")
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
        time.sleep(0.7)  # for animations to finish
        shared_app.desktop.screenshot(folder / screenshot_name(request.node.name))


@pytest.fixture
def session(app: App, request: pytest.FixtureRequest) -> Iterator[Session]:
    session = Session(app)
    yield session
    # The screenshot is taken after this, so leave the session open; the next
    # one is new anyway, and a run is short.
    assert app.running(), "the app exited during the test"
