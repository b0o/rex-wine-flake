"""Pin a Rex for Windows build from Superlogical's update feed.

    nix run .#update [-- BUILD]     pin the newest build, or BUILD
    nix run .#update -- --check     only report whether a newer build exists
    nix run .#update -- --fetch     add the pinned build to the Nix store

Run it in a checkout of this repository. It checks the build's size and its
Ed25519 signature the way the app's own updater does, checks that the app
still imports what the normaliz.dll proxy relies on, rewrites
pkgs/rex-wine-app/sources.json, and adds the build to the Nix store. Without
BUILD it only moves forward: it never pins a build older than the pinned one.

It also checks that the update feed address inside the app is still
REX_WINE_FEED_URL (or redirects to it), and records feedTag: an HMAC of that
address keyed with a digest of the whole file. rex-wine-fetch-app uses it to
recognise the address in the pinned build, so only someone with the file can
use the tag to test a guessed address.

From the feed and the public Windows changelog it records the build's release
date and full version (e.g. 0.1.1-preview.59), and writes the README's badge
(.github/badges/rex-wine-app.json). A build the changelog doesn't list yet
isn't pinned; the next run tries again.

The feed's address and the update key are private, so they come from the
environment, never from the repository:

    REX_WINE_FEED_URL    the update feed's address
    REX_WINE_UPDATE_KEY  Superlogical's Ed25519 update key, base64

Nothing it prints contains either, or a download link. Every address it
requests, and every redirect, must be https on Superlogical's domain.
"""

import argparse
import base64
import binascii
import dataclasses
import datetime
import email.utils
import hashlib
import hmac
import html
import http.client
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

# Addresses are only requested on this domain.
DOMAIN = "superlogical.com"
# A feed address template inside the app.
FEED_TEMPLATE = re.compile(rb"https://[\x21-\x7e]{1,200}/%s/[\x21-\x7e]{1,200}\.xml")
# Printable ASCII only: no spaces, control characters or line breaks.
PRINTABLE = re.compile(r"[\x21-\x7e]{1,2000}")
# What versions and server releases may look like.
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,39}")

TIMEOUT = 60  # seconds, per connection and read
MAX_FEED = 10 * 1024**2
MAX_APP = 512 * 1024**2
MAX_CHANGELOG = 10 * 1024**2

# The public changelog; each entry's anchor is windows-<full version>.
CHANGELOG = "https://www.superlogical.com/rex/changelog?platform=windows"
CHANGELOG_ENTRY = re.compile(r'id="windows-([0-9A-Za-z.+-]{1,40})"')

# The README's badge for the pinned build, read by shields.io's endpoint badge.
BADGE = ".github/badges/rex-wine-app.json"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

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


def official(url: str) -> bool:
    """Whether url is a plain https address on Superlogical's domain."""
    if not PRINTABLE.fullmatch(url):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (
        parts.scheme == "https"
        and parts.username is None
        and parts.password is None
        and port is None
        and (host == DOMAIN or host.endswith("." + DOMAIN))
    )


class OfficialRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to Superlogical's domain."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not official(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OFFICIAL = urllib.request.build_opener(OfficialRedirects)


def local_name(name: str) -> str:
    """A tag or attribute name without its XML namespace."""
    return name.rsplit("}", 1)[-1]


def child_text(element: ET.Element, name: str) -> str:
    return next((c.text or "" for c in element if local_name(c.tag) == name), "").strip()


def attribute(element: ET.Element, name: str) -> str:
    return next((v for k, v in element.attrib.items() if local_name(k) == name), "").strip()


def in_github_actions() -> bool:
    return bool(os.environ.get("GITHUB_ACTIONS"))


def mask(value: str | None) -> None:
    """Keep a value out of GitHub Actions logs."""
    if value and in_github_actions():
        # Workflow commands are one line; escape as GitHub expects.
        escaped = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::add-mask::{escaped}")


def mask_url(url: str) -> None:
    """Keep an address, and its parts, out of GitHub Actions logs.

    GitHub only hides exact strings, so an error naming just the host or the
    path would otherwise show it.
    """
    mask(url)
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return
    for value in (parts.hostname, parts.path, parts.query):
        if value and len(value) > 1:
            mask(value)


def github_output(**values: int | str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for key, value in values.items():
                if not PRINTABLE.fullmatch(str(value)):
                    fail(f"refusing to write {key} to the step outputs")
                f.write(f"{key}={value}\n")


def fetch(url: str, what: str, limit: int) -> bytes:
    """The body at url, at most limit bytes. Errors don't print the address."""
    if not official(url):
        fail(f"{what} isn't an https address on {DOMAIN}; not requesting it")
    try:
        with OFFICIAL.open(url, timeout=TIMEOUT) as response:
            data = response.read(limit + 1)
    except (OSError, http.client.HTTPException, ValueError):
        fail(f"couldn't download {what}")
    if len(data) > limit:
        fail(f"{what} is larger than expected")
    return data


@dataclasses.dataclass(frozen=True)
class Build:
    """A build from the update feed whose fields have been checked."""

    build: int
    version: str
    server: str
    url: str
    length: int
    signature: str
    released: datetime.datetime  # in UTC


class Item:
    """A build in the update feed. Its fields are checked by verified()."""

    def __init__(self, element: ET.Element) -> None:
        build = child_text(element, "version")
        self.build = int(build) if build.isdecimal() and len(build) < 10 else None
        self.element = element

    def verified(self) -> Build:
        """Check the fields this script uses, so none can carry anything else."""
        build = self.build
        enclosure = self.element.find("enclosure")
        if build is None or enclosure is None:
            fail(f"build {build} in the update feed has no download")
        version = child_text(self.element, "shortVersionString")
        url = (enclosure.get("url") or "").strip()
        length = (enclosure.get("length") or "").strip()
        # The Rex release the build was made from: the bundled Windows server's
        # version. Not a minimum; the app works with older servers, minus features.
        match = re.search(r"Rex (\d+\.\d+\.\d+[^\s<]*)", self.element.findtext("description") or "")
        server = match.group(1) if match else ""
        try:
            signature = base64.b64decode(attribute(enclosure, "edSignature"), validate=True)
        except (binascii.Error, ValueError):
            signature = b""
        try:
            released = email.utils.parsedate_to_datetime(child_text(self.element, "pubDate"))
        except (TypeError, ValueError):
            fail(f"build {build}'s release date in the update feed is malformed")
        if released.tzinfo is None:
            fail(f"build {build}'s release date in the update feed has no time zone")
        if not VERSION.fullmatch(version) or not VERSION.fullmatch(server):
            fail(f"build {build}'s version or Rex release in the update feed is malformed")
        if not length.isdecimal() or not 0 < int(length) <= MAX_APP:
            fail(f"build {build}'s size in the update feed is malformed")
        if len(signature) != 64:
            fail(f"build {build}'s signature in the update feed is malformed")
        if not official(url):
            fail(f"build {build}'s download isn't an https address on {DOMAIN}")
        return Build(
            build=build,
            version=version,
            server=server,
            url=url,
            length=int(length),
            signature=base64.b64encode(signature).decode(),
            released=released.astimezone(datetime.UTC).replace(microsecond=0),
        )


def read_feed(url: str) -> list[Item]:
    try:
        root = ET.fromstring(fetch(url, "the update feed", MAX_FEED))
    except ET.ParseError:
        fail("the update feed isn't valid XML")
    return [item for item in map(Item, root.iter("item")) if item.build is not None]


def check_signature(data: bytes, signature: str, key: str) -> bool:
    try:
        public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(key, validate=True))
    except (binascii.Error, ValueError):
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


def tag_key(data: bytes) -> bytes:
    """The key for feed_tag: a digest of the app that isn't its published hash.

    Keep in sync with rex-wine-fetch-app.
    """
    return hashlib.sha256(b"rex-wine feed tag\0" + data).digest()


def feed_tag(key: bytes, template: bytes) -> str:
    """An HMAC of a feed address template. Keep in sync with rex-wine-fetch-app."""
    return hmac.new(key, template, hashlib.sha256).hexdigest()


def leads_to(url: str, feed: str) -> bool:
    """Whether url is the feed's address, or redirects to it.

    Only addresses on Superlogical's domain are requested.
    """
    if url == feed:
        return True
    if not official(url):
        return False
    try:
        with OFFICIAL.open(url, timeout=TIMEOUT) as response:
            return response.geturl() == feed
    except (OSError, http.client.HTTPException, ValueError):
        return False


def app_feed_tag(data: bytes, build: int, channel: str, feed: str) -> str:
    """The tag of the app's feed address, which must lead to feed."""
    for template in sorted(set(FEED_TEMPLATE.findall(data))):
        url = template.decode().replace("%s", channel)
        mask_url(url)
        if leads_to(url, feed):
            return feed_tag(tag_key(data), template)
    fail(
        f"build {build}'s update feed address isn't REX_WINE_FEED_URL and doesn't redirect "
        "to it. The feed may have moved: check the app, and update the secret if so"
    )


def changelog_version(build: int) -> str | None:
    """The full version (e.g. 0.1.1-preview.59) of the changelog entry for build.

    None if the changelog doesn't list the build (yet).
    """
    page = fetch(CHANGELOG, "the changelog", MAX_CHANGELOG).decode(errors="replace")
    entries = list(CHANGELOG_ENTRY.finditer(page))
    for entry, following in zip(entries, [*entries[1:], None], strict=True):
        text = page[entry.end() : following.start() if following else len(page)]
        text = html.unescape(re.sub(r"<[^>]*>", " ", text))
        match = re.search(r"\bBuild (\d+)\b", text)
        if match and int(match.group(1)) == build:
            return entry.group(1)
    return None


def badge(full_version: str, released: datetime.datetime) -> str:
    """The badge file's contents. Keep in sync with scripts/automerge.py."""
    month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][
        released.month - 1
    ]
    message = f"{full_version} ({month} {released.day})"
    value = {"schemaVersion": 1, "label": "Rex Windows client", "message": message, "color": "blue"}
    return json.dumps(value, indent=2) + "\n"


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

    feed = os.environ.get("REX_WINE_FEED_URL", "").strip()
    key = os.environ.get("REX_WINE_UPDATE_KEY", "").strip()
    if not feed:
        fail("set REX_WINE_FEED_URL to the update feed's address")
    mask_url(feed)
    if not official(feed):
        fail(f"REX_WINE_FEED_URL isn't an https address on {DOMAIN}")
    feed_host = urllib.parse.urlsplit(feed).hostname

    items = read_feed(feed)
    if not items:
        fail("the update feed has no builds")
    newest = max(items, key=lambda item: item.build or 0)
    pinned = sources["build"]

    if args.check:
        if (newest.build or 0) > pinned:
            print(f"build {newest.build} is available (pinned: {pinned})")
            github_output(newer=newest.build or 0)
        else:
            print(f"build {pinned} is the newest")
        return

    if not key:
        fail("set REX_WINE_UPDATE_KEY to Superlogical's update key")

    if args.fetch:
        wanted = pinned
    elif args.build:
        wanted = args.build
    elif (newest.build or 0) > pinned:
        wanted = newest.build
    else:
        # Never go back on our own: the feed could be stale or tampered with.
        print(f"build {pinned} is the newest")
        return
    found = next((i for i in items if i.build == wanted), None)
    if found is None:
        fail(f"the feed has no build {wanted}")
    item = found.verified()
    if not args.fetch and item.build == pinned:
        print(f"build {pinned} is already pinned")
        return
    if not args.fetch and item.build < pinned:
        print(f"note: build {item.build} is older than the pinned build {pinned}")

    download_host = urllib.parse.urlsplit(item.url).hostname
    mask_url(item.url)

    full_version = ""
    if not args.fetch:
        listed = changelog_version(item.build)
        if listed is None:
            # The changelog can lag behind the feed; the next run tries again.
            print(f"the changelog doesn't list build {item.build} yet; not pinning it")
            return
        full_version = listed
        if not full_version.startswith(item.version + "-") and full_version != item.version:
            fail(
                f"the changelog's version for build {item.build} doesn't match the feed's "
                f"version {item.version}"
            )

    # Neither address may ever be committed.
    for host in {feed_host, download_host}:
        if host and repository_mentions(root, host):
            fail("the repository contains a private host name; remove it before going on")

    print(f"downloading build {item.build}")
    data = fetch(item.url, f"build {item.build}", item.length)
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

    tag = app_feed_tag(data, item.build, sources["channel"], feed)

    sources.update(
        build=item.build,
        version=item.version,
        server=item.server,
        hash=file_hash,
        signature=item.signature,
        feedTag=tag,
        fullVersion=full_version,
        released=item.released.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    text = json.dumps(sources, indent=2) + "\n"
    badge_text = badge(full_version, item.released)
    for host in {feed_host, download_host}:
        if host and host.lower() in (text + badge_text).lower():
            fail("the new sources.json or badge would contain a private host name")
    sources_path.write_text(text)
    (root / BADGE).parent.mkdir(parents=True, exist_ok=True)
    (root / BADGE).write_text(badge_text)
    add_to_store(data)
    print(
        f"pinned build {item.build} ({full_version}, released "
        f"{item.released:%Y-%m-%d}, built from Rex {item.server})"
    )
    github_output(
        build=item.build,
        version=item.version,
        server=item.server,
        full_version=full_version,
        released=f"{item.released:%Y-%m-%d}",
        changelog=f"{CHANGELOG}#windows-{full_version}",
    )


if __name__ == "__main__":
    # Keep output in order with stderr when piped, as in CI logs.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except Exception as error:
        # A traceback could name part of a private address, which CI logs
        # would show; give only the kind of error there.
        if in_github_actions():
            fail(f"unexpected error ({type(error).__name__}); run it locally to see the details")
        raise
