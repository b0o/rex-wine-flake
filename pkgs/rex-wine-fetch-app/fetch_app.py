"""Add a Rex for Windows build to the Nix store, where rex-wine-app looks for it.

    rex-wine-fetch-app [--no-verify] [--pinned | --as-is] [LINK | FILE]

Takes the download link Superlogical gives Rex Discord members, or a file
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

If the file isn't the pinned build, it says which build it is (by its hash,
from sources.json's history, or else by its size in the feed) and offers to
download the pinned build from the feed instead, to keep the file, or to
cancel; --pinned and --as-is choose without asking. The feed address comes
from the saved address, from a known build by its feedTag, or else from the
addresses the app names, trusted only once the pinned build downloaded from
it matches the pinned hash.

Errors never print a link or an address, not even in a traceback.

The package's wrapper sets REX_WINE_SOURCES (the pinned build's sources.json),
REX_WINE_FLAKE_REF and REX_WINE_FLAKE_REV (the flake and its revision, for
what it prints), and a default SSL_CERT_FILE.
"""

import argparse
import base64
import contextlib
import dataclasses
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


@dataclasses.dataclass(frozen=True)
class FeedBuild:
    url: str
    length: int
    version: str


def read_feed(url: str) -> dict[int, FeedBuild] | None:
    """The feed's builds, or None if url isn't a readable update feed."""
    if not official(url):
        return None
    try:
        with OFFICIAL.open(url, timeout=TIMEOUT) as response:
            data = response.read(MAX_FEED + 1)
        if len(data) > MAX_FEED:
            return None
        root = ET.fromstring(data)
    except (*REQUEST_ERRORS, ET.ParseError):
        return None
    builds = {}
    for item in root.iter("item"):
        enclosure = item.find("enclosure")
        build = child_text(item, "version").strip()
        length = (enclosure.get("length") or "").strip() if enclosure is not None else ""
        if enclosure is not None and build.isdecimal() and len(build) < 10:
            builds[int(build)] = FeedBuild(
                url=(enclosure.get("url") or "").strip(),
                length=int(length) if length.isdecimal() and len(length) < 12 else -1,
                version=child_text(item, "shortVersionString").strip(),
            )
    return builds or None


def feed_builds(url: str) -> dict[int, FeedBuild]:
    """The feed's builds; fails if it can't be read."""
    if not official(url):
        fail(f"the update feed isn't on {DOMAIN}; not using it")
    builds = read_feed(url)
    if builds is None:
        fail("couldn't read the update feed")
    return builds


def download_pinned(builds: dict[int, FeedBuild], pinned: dict, exe: Path) -> None:
    """Download the pinned build from the feed's builds; its hash must match the pin."""
    entry = builds.get(pinned["build"])
    if entry is None or not official(entry.url):
        fail(f"the update feed's download of build {pinned['build']} isn't usable")
    note(f"downloading Rex for Windows build {pinned['build']} from its update feed")
    download(entry.url, exe, "the download failed", OFFICIAL.open)
    if file_hash(exe) != pinned["hash"]:
        fail(f"the feed's build {pinned['build']} doesn't match the hash rex-wine pins; not added")


def fetch_pinned(feed: str, pinned: dict, exe: Path) -> None:
    """Download the pinned build from the feed; its hash must match the pin."""
    entry = feed_builds(feed).get(pinned["build"])
    url = entry.url if entry else ""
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


def tagged_feed(data: bytes, tag: str, channel: str) -> str | None:
    """The feed address in the app whose feedTag is tag, if it's on Superlogical's domain."""
    key = tag_key(data)
    template = next(
        (t for t in set(FEED_TEMPLATE.findall(data)) if hmac.compare_digest(feed_tag(key, t), tag)),
        None,
    )
    if template is None:
        return None
    url = template.decode().replace("%s", channel)
    return url if official(url) else None


def candidate_feeds(data: bytes, channel: str) -> list[str]:
    """Addresses in the app that may be its feed; only those on Superlogical's domain."""
    urls = {t.decode().replace("%s", channel) for t in FEED_TEMPLATE.findall(data)}
    return sorted(url for url in urls if official(url))[:10]


def save_feed_url(url: str) -> None:
    """Save the feed address, readable only by you, unless one is already set."""
    if saved_feed():
        return
    path = feed_file()
    write_private(path, url + "\n")
    note(f"Saved the app's update feed address to {path}.")
    note("Next time, run fetch-app without arguments to download the pinned build.")


def save_feed(exe: Path, pinned: dict) -> None:
    """Save the update-feed address named in the pinned build."""
    tag = pinned.get("feedTag")
    if tag and (url := tagged_feed(exe.read_bytes(), tag, pinned["channel"])):
        save_feed_url(url)


def app_full_version(data: bytes, version: str) -> str | None:
    """The app's full version (e.g. 0.1.1-preview.59), if it names exactly one."""
    pattern = re.escape(version.encode()) + rb"-[a-z]{1,20}\.[0-9]{1,6}"
    found = set(re.findall(rb"(?<![0-9A-Za-z.])" + pattern + rb"(?![0-9A-Za-z.])", data))
    return found.pop().decode() if len(found) == 1 else None


def build_label(entry: dict) -> str:
    """E.g. "0.1.1-preview.59 (build 879)"."""
    full = entry.get("fullVersion")
    return f"{full} (build {entry['build']})" if full else f"build {entry['build']}"


def choose(options: list[tuple[str, str]], preset: str | None) -> str:
    """Ask which option to take; preset is the choice from a flag, if any."""
    keys = [key for key, _ in options]
    if preset:
        if preset not in keys:
            fail(f"--{preset} isn't possible here")
        return preset
    if not sys.stdin.isatty():
        flags = " or ".join(f"--{key}" for key in keys if key != "cancel")
        fail(f"not the pinned build; run it in a terminal to choose, or pass {flags}", 2)
    for number, (_, text) in enumerate(options, 1):
        print(f"  [{number}] {text}", file=sys.stderr)
    while True:
        try:
            answer = input(f"Choose [1-{len(options)}, default 1]: ").strip() or "1"
        except EOFError:
            answer = str(len(options))
        if answer.isdecimal() and 1 <= int(answer) <= len(options):
            return keys[int(answer) - 1]


def other_build(exe: Path, sources: dict, preset: str | None) -> tuple[str, int | None]:
    """Handle a file that isn't the pinned build.

    Returns what was chosen ("pinned", "as-is" or "older") and the file's
    build number, if known.

    Offers to download the pinned build from the update feed instead. The feed
    address comes from the saved address, from the app itself by its build's
    feedTag if sources.json knows the build, or else from the addresses the
    app names; an address found that last way is only trusted (and saved) once
    the pinned build downloaded from it matches the pinned hash.
    """
    data = exe.read_bytes()
    channel = sources["channel"]
    entry = next((e for e in sources.get("history", []) if e["hash"] == file_hash(exe)), None)

    feeds: list[tuple[str, bool]] = []
    if saved := saved_feed():
        feeds.append((saved, True))
    if entry and (url := tagged_feed(data, entry["feedTag"], channel)):
        feeds.append((url, True))
    feeds += [(url, False) for url in candidate_feeds(data, channel)]
    feed, builds, trusted = None, None, False
    for url, verified in feeds:
        if builds := read_feed(url):
            feed, trusted = url, verified
            break

    given: int | None = entry["build"] if entry else None
    label = build_label(entry) if entry else None
    if given is None and builds:
        sizes = [b for b, e in builds.items() if e.length == exe.stat().st_size]
        if len(sizes) == 1:
            given = sizes[0]
            full = app_full_version(data, builds[given].version)
            label = build_label({"build": given, "fullVersion": full})
    pinned_label = build_label(sources)

    if given is None:
        print(
            f"\nThis isn't the Rex for Windows build rex-wine pins ({pinned_label}).",
            file=sys.stderr,
        )
        relation = "other"
    elif given > sources["build"]:
        note(f"\nThis is Rex for Windows {label}, newer than {pinned_label}, which rex-wine pins.")
        relation = "newer"
    else:
        note(f"\nThis is Rex for Windows {label}, older than {pinned_label}, which rex-wine pins.")
        relation = "older"

    can_download = bool(feed and builds and sources["build"] in builds)
    options: list[tuple[str, str]] = []
    if can_download:
        options.append(("pinned", f"Download the pinned {pinned_label} instead (recommended)"))
    elif feed:
        note(f"Its update feed no longer has the pinned {pinned_label}.")
    else:
        note("Couldn't find its update feed to download the pinned build from.")
    if relation == "older":
        options.append(
            ("as-is", "Keep this build, with an older rex-wine that pins it, or as it is")
        )
    else:
        options.append(("as-is", "Use this build anyway (rex-wine wasn't tested with it)"))
    options.append(("cancel", "Cancel"))

    choice = choose(options, preset)
    if choice == "cancel":
        fail("not added")
    if choice == "pinned" and feed and builds:
        download_pinned(builds, sources, exe)
        # The pinned hash matched, so this is the feed.
        save_feed_url(feed)
        return "pinned", sources["build"]
    if trusted and feed:
        save_feed_url(feed)
    return ("older" if relation == "older" else "as-is"), given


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
    other = parser.add_mutually_exclusive_group()
    other.add_argument(
        "--pinned",
        dest="preset",
        action="store_const",
        const="pinned",
        help="if it isn't the pinned build, download the pinned build instead",
    )
    other.add_argument(
        "--as-is",
        dest="preset",
        action="store_const",
        const="as-is",
        help="if it isn't the pinned build, add it anyway",
    )
    args = parser.parse_args()

    sources = json.loads(Path(os.environ["REX_WINE_SOURCES"]).read_text())
    flake_ref = os.environ.get("REX_WINE_FLAKE_REF", "<this flake>")
    flake_rev = os.environ.get("REX_WINE_FLAKE_REV", "")
    # Which flake's pinned build this is, to compare with the build error's.
    flake = f"rex-wine-flake {flake_rev[:7]}" if flake_rev else "this rex-wine-flake"

    source: str | None = args.source
    feed = None if source else saved_feed()
    if not source and not feed:
        if not sys.stdin.isatty():
            parser.print_usage(sys.stderr)
            sys.exit(2)
        source = input("Rex for Windows download link or downloaded file: ").strip()

    outcome, given = "pinned", None
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "rexapp.exe"
        if source:
            get_source(source, exe, args.no_verify)
        elif feed:
            fetch_pinned(feed, sources, exe)
        if file_hash(exe) == sources["hash"]:
            if source:
                save_feed(exe, sources)
        else:
            outcome, given = other_build(exe, sources, args.preset)
        exe_hash = file_hash(exe)
        store_path = subprocess.run(
            ["nix-store", "--add-fixed", "sha256", str(exe)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    print()
    if outcome == "pinned":
        print(f"Added Rex for Windows {build_label(sources)} to the Nix store:")
        print(f"  {store_path}")
        print(f"It's the build {flake} pins, so rex-wine can be built now.")
    else:
        override = f'rex-wine-app.override {{ hash = "{exe_hash}"; }}'
        print(f"""Added this Rex for Windows build to the Nix store:
  {store_path}

It isn't the build {flake} pins ({build_label(sources)}).""")
        if outcome == "older":
            history = history_url(flake_ref)
            print(f"""
To use the version of rex-wine that pinned it, find its commit ("update to
build {given}") in the history of pkgs/rex-wine-app/sources.json{":" if history else "."}""")
            if history:
                print(f"  {history}")
            print(f"""and pin your rex-wine input to it, e.g.
  inputs.rex-wine.url = "{flake_ref}/<commit>";
Not every build was pinned. Or use it with this version of rex-wine:""")
        else:
            print("Update rex-wine to a version that pins it, or use it as it is:")
        print(f"""
  Home Manager:  programs.rex-wine.app.hash = "{exe_hash}";
  Package:       rex-wine.override {{ rex-wine-app = {override}; }}

A build rex-wine wasn't tested with may not work under Wine, and some of its
features may need a newer Rex server.""")
    print()
    print("If it's ever missing, building rex-wine fails and shows the command that")
    print("adds it again.")


def history_url(flake_ref: str) -> str | None:
    """The GitHub page listing sources.json's history, for a github: flake reference."""
    match = re.fullmatch(r"github:([\w.-]+)/([\w.-]+)(?:/[\w./-]+)?", flake_ref)
    if not match:
        return None
    return f"https://github.com/{match[1]}/{match[2]}/commits/main/pkgs/rex-wine-app/sources.json"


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
