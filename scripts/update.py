"""Pin a Rex for Windows build from Superlogical's update feed.

    nix run .#update [-- BUILD]     pin the newest build, or BUILD
    nix run .#update -- --check     only report whether a newer build exists
    nix run .#update -- --fetch     add the pinned build to the Nix store

Run it in a checkout of this repository. It checks the build's size and its
Ed25519 signature the way the app's own updater does, checks that the app
still imports what the normaliz.dll proxy relies on, and rewrites
pkgs/rex-wine-app/sources.json.

The feed's address and the update key are private, so they come from the
environment, never from the repository:

    REX_WINE_FEED_URL    the update feed's address
    REX_WINE_UPDATE_KEY  Superlogical's Ed25519 update key, base64

Nothing it prints contains either, or a download link.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NoReturn

import pefile
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def local_name(name: str) -> str:
    """A tag or attribute name without its XML namespace."""
    return name.rsplit("}", 1)[-1]


def child_text(element: ET.Element, name: str) -> str:
    return next((c.text or "" for c in element if local_name(c.tag) == name), "")


def attribute(element: ET.Element, name: str) -> str:
    return next((v for k, v in element.attrib.items() if local_name(k) == name), "")


# What the normaliz.dll proxy (pkgs/rex-normaliz-proxy) needs the app to import.
PROXY_IMPORTS = {
    "normaliz.dll": ["IdnToAscii", "IdnToUnicode"],
    "user32.dll": [
        "IsZoomed",
        "GetWindowPlacement",
        "GetWindowLongW",
        "GetWindowLongPtrW",
        "RegisterClassExW",
    ],
}


def fail(message: str) -> NoReturn:
    print(f"update: {message}", file=sys.stderr)
    sys.exit(1)


def in_github_actions() -> bool:
    return bool(os.environ.get("GITHUB_ACTIONS"))


def mask(value: str | None) -> None:
    """Keep a value out of GitHub Actions logs."""
    if value and in_github_actions():
        print(f"::add-mask::{value}")


def github_output(**values: object) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for key, value in values.items():
                f.write(f"{key}={value}\n")


def fetch(url: str, what: str) -> bytes:
    """The body at url. Errors don't print the address."""
    try:
        with urllib.request.urlopen(url) as response:
            return response.read()
    except OSError:
        fail(f"couldn't download {what}")


class Item:
    """A build in the update feed."""

    def __init__(self, element: ET.Element) -> None:
        enclosure = element.find("enclosure")
        if enclosure is None:
            fail("a build in the update feed has no download")
        self.build = int(child_text(element, "version") or 0)
        self.version = child_text(element, "shortVersionString")
        self.url = enclosure.get("url") or ""
        self.length = int(enclosure.get("length") or -1)
        self.signature = attribute(enclosure, "edSignature")
        # The Rex release the build was made from: the oldest server it supports.
        match = re.search(r"Rex (\d+\.\d+\.\d+[^\s<]*)", element.findtext("description") or "")
        self.server = match.group(1) if match else ""


def read_feed(url: str) -> list[Item]:
    root = ET.fromstring(fetch(url, "the update feed"))
    return [Item(item) for item in root.iter("item")]


def check_signature(data: bytes, signature: str, key: str) -> bool:
    try:
        public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(key))
    except ValueError:
        fail("REX_WINE_UPDATE_KEY isn't a base64 Ed25519 public key")
    try:
        public_key.verify(base64.b64decode(signature), data)
    except InvalidSignature:
        return False
    return True


def missing_proxy_imports(data: bytes) -> list[str]:
    pe = pefile.PE(data=data, fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    imports = {
        entry.dll.decode().lower(): {i.name.decode() for i in entry.imports if i.name}
        for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])
    }
    return [
        f"{dll}!{name}"
        for dll, names in PROXY_IMPORTS.items()
        for name in names
        if name not in imports.get(dll, set())
    ]


def repository_mentions(root: Path, text: str) -> bool:
    result = subprocess.run(["git", "-C", str(root), "grep", "-qiF", "--", text])
    return result.returncode == 0


def add_to_store(data: bytes) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "rexapp.exe"
        exe.write_bytes(data)
        subprocess.run(["nix-store", "--add-fixed", "sha256", str(exe)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(prog="update", description="Pin a Rex for Windows build.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("build", nargs="?", type=int, help="the build to pin (default: the newest)")
    mode.add_argument(
        "--check", action="store_true", help="only report whether a newer build exists"
    )
    mode.add_argument("--fetch", action="store_true", help="add the pinned build to the Nix store")
    args = parser.parse_args()

    try:
        root = Path(
            subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
    except subprocess.CalledProcessError:
        fail("run this in a checkout of rex-wine-flake")
    sources_path = root / "pkgs/rex-wine-app/sources.json"
    if not sources_path.is_file():
        fail(f"{sources_path} is missing")
    sources = json.loads(sources_path.read_text())

    feed = os.environ.get("REX_WINE_FEED_URL")
    key = os.environ.get("REX_WINE_UPDATE_KEY")
    if not feed:
        fail("set REX_WINE_FEED_URL to the update feed's address")
    feed_host = urllib.parse.urlsplit(feed).hostname
    mask(feed)
    mask(feed_host)

    items = read_feed(feed)
    if not items:
        fail("the update feed has no builds")
    newest = max(items, key=lambda item: item.build)
    pinned = sources["build"]

    if args.check:
        if newest.build > pinned:
            print(f"build {newest.build} is available (pinned: {pinned})")
            github_output(newer=newest.build)
        else:
            print(f"build {pinned} is the newest")
        return

    if not key:
        fail("set REX_WINE_UPDATE_KEY to Superlogical's update key")

    wanted = pinned if args.fetch else (args.build or newest.build)
    item = next((i for i in items if i.build == wanted), None)
    if item is None:
        fail(f"the feed has no build {wanted}")
    if not args.fetch and item.build == pinned:
        print(f"build {pinned} is already pinned")
        return

    download_host = urllib.parse.urlsplit(item.url).hostname
    mask(item.url)
    mask(download_host)

    # Neither address may ever be committed.
    for host in {feed_host, download_host}:
        if host and repository_mentions(root, host):
            fail("the repository contains a private host name; remove it before going on")

    print(f"downloading build {item.build}")
    data = fetch(item.url, f"build {item.build}")
    if len(data) != item.length:
        fail(f"build {item.build}'s size doesn't match the feed")
    if not check_signature(data, item.signature, key):
        fail(f"build {item.build} is not signed with Superlogical's update key; don't use it")
    file_hash = "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()

    if args.fetch:
        if file_hash != sources["hash"]:
            fail(f"build {item.build}'s hash doesn't match sources.json")
        add_to_store(data)
        return

    missing = missing_proxy_imports(data)
    if missing:
        fail(
            f"build {item.build} no longer imports what the normaliz.dll proxy relies on: "
            f"{', '.join(missing)}\n"
            "update: the proxy (pkgs/rex-normaliz-proxy) needs another way in; see docs/"
        )

    sources.update(
        build=item.build,
        version=item.version,
        server=item.server,
        hash=file_hash,
        signature=item.signature,
    )
    sources_path.write_text(json.dumps(sources, indent=2) + "\n")
    print(
        f"pinned build {item.build} "
        f"(version {item.version}, needs Rex server {item.server} or newer)"
    )
    github_output(build=item.build, version=item.version, server=item.server)


if __name__ == "__main__":
    # Keep output in order with stderr when piped, as in CI logs.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)
    main()
