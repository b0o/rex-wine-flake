"""Add a Rex for Windows build to the Nix store, where rex-wine-app looks for it.

    rex-wine-fetch-app [--no-verify] [LINK | FILE]

Takes the download link Superlogical gives enrolled testers, or a file
downloaded from it. The link is used once and neither printed nor saved.

The app names its update feed. When the pinned build is added and no feed is
saved yet, the feed address is saved to $XDG_CONFIG_HOME/rex-wine/feed-url
(readable only by you); after that, run without arguments to download the
pinned build from the feed. REX_WINE_FEED_URL overrides the saved address.
Without a feed, it asks for a link or file. The feed, and downloads from it,
are only requested over https on Superlogical's domain.

sources.json's feedTag tells the address apart from any other text in the
app that looks like one: it's an HMAC of the address keyed with a digest of
the whole file, so only someone with the file can test a guess against it.

Errors never print a link or an address, not even in a traceback.

The package's wrapper sets REX_WINE_SOURCES (the pinned build's sources.json),
REX_WINE_FLAKE_REF, and a default SSL_CERT_FILE.
"""

import argparse
import base64
import contextlib
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NoReturn

from signify.authenticode import AuthenticodeFile

PUBLISHER = "Superlogical, Inc."
# The update feed, and downloads from it, are only used on this domain.
DOMAIN = "superlogical.com"
# A feed address template inside the app.
FEED_TEMPLATE = re.compile(rb"https://[\x21-\x7e]{1,200}/%s/[\x21-\x7e]{1,200}\.xml")
# Printable ASCII only: no spaces, control characters or line breaks.
PRINTABLE = re.compile(r"[\x21-\x7e]{1,2000}")

TIMEOUT = 60  # seconds, per connection and read
MAX_FEED = 10 * 1024**2
MAX_APP = 512 * 1024**2
# What a failed request can raise; none of it is printed, as it can name the address.
REQUEST_ERRORS = (OSError, http.client.HTTPException, ValueError)


def fail(message: str, status: int = 1) -> NoReturn:
    print(f"rex-wine-fetch-app: {message}", file=sys.stderr)
    sys.exit(status)


def note(message: str) -> None:
    print(message, file=sys.stderr)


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
    return next((c.text or "" for c in element if local_name(c.tag) == name), "")


def attribute(element: ET.Element, name: str) -> str:
    return next((v for k, v in element.attrib.items() if local_name(k) == name), "")


def download(url: str, dest: Path, failure: str, open_url=urllib.request.urlopen) -> None:
    try:
        with open_url(url, timeout=TIMEOUT) as response, dest.open("wb") as out:
            copied = 0
            while chunk := response.read(1024**2):
                copied += len(chunk)
                if copied > MAX_APP:
                    fail("the download is larger than any Rex for Windows build")
                out.write(chunk)
    except REQUEST_ERRORS:
        fail(failure)


def file_hash(path: Path) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(path.read_bytes()).digest()).decode()


def feed_file() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "rex-wine" / "feed-url"


def saved_feed() -> str | None:
    if url := os.environ.get("REX_WINE_FEED_URL"):
        return url
    with contextlib.suppress(FileNotFoundError):
        return feed_file().read_text().strip() or None
    return None


def feed_builds(url: str) -> dict[int, str]:
    """The feed's builds and their download addresses."""
    if not official(url):
        fail(f"the update feed isn't on {DOMAIN}; not using it")
    try:
        with OFFICIAL.open(url, timeout=TIMEOUT) as response:
            data = response.read(MAX_FEED + 1)
        if len(data) > MAX_FEED:
            fail("the update feed is larger than expected")
        root = ET.fromstring(data)
    except (*REQUEST_ERRORS, ET.ParseError):
        fail("couldn't read the update feed")
    builds = {}
    for item in root.iter("item"):
        enclosure = item.find("enclosure")
        build = child_text(item, "version").strip()
        if enclosure is not None and build.isdecimal() and len(build) < 10:
            builds[int(build)] = (enclosure.get("url") or "").strip()
    return builds


def fetch_pinned(feed: str, pinned: dict, exe: Path) -> None:
    """Download the pinned build from the feed; its hash must match the pin."""
    url = feed_builds(feed).get(pinned["build"])
    if not url:
        fail(
            f"the update feed no longer has build {pinned['build']}. Download the app from "
            "Rex's Installation page and pass the link or file, or update rex-wine"
        )
    if not official(url):
        fail(f"the update feed's download isn't on {DOMAIN}; not using it")
    note(f"downloading Rex for Windows build {pinned['build']} from its update feed")
    download(url, exe, "the download failed", OFFICIAL.open)
    if file_hash(exe) != pinned["hash"]:
        fail(f"the feed's build {pinned['build']} doesn't match the hash rex-wine pins; not added")


def tag_key(data: bytes) -> bytes:
    """The key for feed_tag: a digest of the app that isn't its published hash.

    Keep in sync with scripts/update.py.
    """
    return hashlib.sha256(b"rex-wine feed tag\0" + data).digest()


def feed_tag(key: bytes, template: bytes) -> str:
    """An HMAC of a feed address template. Keep in sync with scripts/update.py."""
    return hmac.new(key, template, hashlib.sha256).hexdigest()


def write_private(path: Path, text: str) -> None:
    """Write a file only you can read, replacing (not following) what's there."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".feed-url-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def save_feed(exe: Path, pinned: dict) -> None:
    """Save the update-feed address named in the pinned build."""
    tag = pinned.get("feedTag")
    if not tag:
        return
    data = exe.read_bytes()
    key = tag_key(data)
    template = next(
        (t for t in set(FEED_TEMPLATE.findall(data)) if hmac.compare_digest(feed_tag(key, t), tag)),
        None,
    )
    if template is None:
        return
    url = template.decode().replace("%s", pinned["channel"])
    if not official(url):
        return
    path = feed_file()
    write_private(path, url + "\n")
    note(f"Saved the app's update feed address to {path}.")
    note("Next time, run fetch-app without arguments to download the pinned build.")


def signature_problem(exe: Path) -> str | None:
    """Why the file isn't signed by Superlogical, or None if it is.

    Superlogical signs the app (Authenticode). signify checks the signature,
    its timestamp and its chain to a root in Microsoft's trusted-root list,
    the list Windows uses. Anyone can get a certificate from those roots, so
    the signer must also be Superlogical.
    """
    note("checking its signature")
    try:
        with exe.open("rb") as f:
            signers = [
                ", ".join(chain[-1].subject.get_components("O")) or chain[-1].subject.dn
                for _, _, chains in AuthenticodeFile.from_stream(f).verify()
                for chain in chains
            ]
    except Exception as error:  # signify raises many kinds of errors
        return f"its signature is missing or invalid ({str(error).rstrip('.')})"
    if PUBLISHER in signers:
        return None
    return f"it's signed by someone else ({', '.join(signers) or 'unknown'})"


def confirm_unsigned(reason: str) -> None:
    print(
        f"\nWARNING: This file may not be an official Rex for Windows build: {reason}.\n"
        "Make sure you downloaded the Windows client app from Rex's Installation page.\n",
        file=sys.stderr,
    )
    answer = ""
    if sys.stdin.isatty():
        with contextlib.suppress(EOFError):
            answer = input("Add it to the Nix store anyway? [y/N] ")
    if answer.strip().lower() not in ("y", "yes"):
        fail("not added")


def get_source(source: str, exe: Path, no_verify: bool) -> None:
    """Copy or download a link or file to exe and check it."""
    path = Path(source).expanduser()
    if path.is_file():
        shutil.copyfile(path, exe)
    elif source.startswith("https://"):
        note("downloading Rex for Windows")
        download(source, exe, "the download failed (the link may have expired; get a new one)")
    else:
        fail("not a file or an https:// link", 2)

    with exe.open("rb") as f:
        if f.read(2) != b"MZ":
            fail("that isn't a Windows program")

    if no_verify:
        note("not checking its signature (--no-verify)")
    elif reason := signature_problem(exe):
        confirm_unsigned(reason)
    else:
        print(f"Signed by {PUBLISHER}")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="rex-wine-fetch-app",
        description="Add a Rex for Windows build to the Nix store for rex-wine.",
    )
    parser.add_argument(
        "source",
        nargs="?",
        metavar="LINK | FILE",
        help="the download link, or a downloaded file (default: the saved update feed)",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="don't check that the file is signed by Superlogical",
    )
    args = parser.parse_args()

    pinned = json.loads(Path(os.environ["REX_WINE_SOURCES"]).read_text())
    flake_ref = os.environ.get("REX_WINE_FLAKE_REF", "<this flake>")

    source: str | None = args.source
    feed = None if source else saved_feed()
    if not source and not feed:
        if not sys.stdin.isatty():
            parser.print_usage(sys.stderr)
            sys.exit(2)
        source = input("Rex for Windows download link or downloaded file: ").strip()

    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "rexapp.exe"
        if source:
            get_source(source, exe, args.no_verify)
        elif feed:
            fetch_pinned(feed, pinned, exe)
        exe_hash = file_hash(exe)
        if source and not saved_feed():
            if exe_hash == pinned["hash"]:
                save_feed(exe, pinned)
            else:
                note("The update feed address is only saved from the pinned build.")
        store_path = subprocess.run(
            ["nix-store", "--add-fixed", "sha256", str(exe)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    if exe_hash == pinned["hash"]:
        print(f"Added Rex for Windows build {pinned['build']} (the pinned build) to the Nix store:")
        print(f"  {store_path}")
        print("rex-wine can be built now.")
    else:
        override = f'rex-wine-app.override {{ hash = "{exe_hash}"; }}'
        print(f"""Added this Rex for Windows build to the Nix store:
  {store_path}

It isn't the build this version of rex-wine pins (build {pinned["build"]}). Either
update rex-wine to a version that pins it, or use it as it is:

  Home Manager:  programs.rex-wine.app.hash = "{exe_hash}";
  Package:       rex-wine.override {{ rex-wine-app = {override}; }}

A build rex-wine wasn't tested with may need a newer Rex server, or may not
work under Wine.""")
    print()
    print("The store keeps it while something uses it. If it's garbage-collected, run")
    print(f"nix run {flake_ref}#fetch-app again.")


if __name__ == "__main__":
    # Keep output in order with stderr when piped.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as error:
        # A traceback could contain the download link or the feed address.
        fail(f"unexpected error ({type(error).__name__})")
