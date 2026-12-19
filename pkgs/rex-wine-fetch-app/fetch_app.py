"""Add a Rex for Windows build to the Nix store, where rex-wine-app looks for it.

    rex-wine-fetch-app [--no-verify] [LINK | FILE]

Takes the download link Superlogical gives enrolled testers, or a file
downloaded from it; without either, asks for one. The link is used once and
neither printed nor saved.

The package's wrapper sets REX_WINE_SOURCES (the pinned build's sources.json),
REX_WINE_FLAKE_REF, and a default SSL_CERT_FILE.
"""

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import NoReturn

from signify.authenticode import AuthenticodeFile

PUBLISHER = "Superlogical, Inc."


def fail(message: str, status: int = 1) -> NoReturn:
    print(f"rex-wine-fetch-app: {message}", file=sys.stderr)
    sys.exit(status)


def download(url: str, dest: Path) -> None:
    print("downloading Rex for Windows", file=sys.stderr)
    try:
        with urllib.request.urlopen(url) as response, dest.open("wb") as out:
            shutil.copyfileobj(response, out)
    except OSError:
        # The error would name the link, which isn't printed.
        fail("the download failed (the link may have expired; get a new one)")


def signature_problem(exe: Path) -> str | None:
    """Why the file isn't signed by Superlogical, or None if it is.

    Superlogical signs the app (Authenticode). signify checks the signature,
    its timestamp and its chain to a root in Microsoft's trusted-root list,
    the list Windows uses. Anyone can get a certificate from those roots, so
    the signer must also be Superlogical.
    """
    print("checking its signature", file=sys.stderr)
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


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="rex-wine-fetch-app",
        description="Add a Rex for Windows build to the Nix store for rex-wine.",
    )
    parser.add_argument(
        "source", nargs="?", metavar="LINK | FILE", help="the download link, or a downloaded file"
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
    if not source:
        if not sys.stdin.isatty():
            parser.print_usage(sys.stderr)
            sys.exit(2)
        source = input("Rex for Windows download link or downloaded file: ").strip()

    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "rexapp.exe"
        path = Path(source).expanduser()
        if path.is_file():
            shutil.copyfile(path, exe)
        elif source.startswith("https://"):
            download(source, exe)
        else:
            fail("not a file or an https:// link", 2)

        with exe.open("rb") as f:
            if f.read(2) != b"MZ":
                fail("that isn't a Windows program")

        if args.no_verify:
            print("not checking its signature (--no-verify)", file=sys.stderr)
        elif reason := signature_problem(exe):
            confirm_unsigned(reason)
        else:
            print(f"Signed by {PUBLISHER}")

        digest = hashlib.sha256(exe.read_bytes()).digest()
        file_hash = "sha256-" + base64.b64encode(digest).decode()
        store_path = subprocess.run(
            ["nix-store", "--add-fixed", "sha256", str(exe)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    if file_hash == pinned["hash"]:
        print(f"Added Rex for Windows build {pinned['build']} (the pinned build) to the Nix store:")
        print(f"  {store_path}")
        print("rex-wine can be built now.")
    else:
        override = f'rex-wine-app.override {{ hash = "{file_hash}"; }}'
        print(f"""Added this Rex for Windows build to the Nix store:
  {store_path}

It isn't the build this version of rex-wine pins (build {pinned["build"]}). Either
update rex-wine to a version that pins it, or use it as it is:

  Home Manager:  programs.rex-wine.app.hash = "{file_hash}";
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
    main()
