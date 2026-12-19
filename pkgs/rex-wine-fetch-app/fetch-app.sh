# Adds a Rex for Windows build to the Nix store, where the rex-wine-app
# package looks for it.
#
#   rex-wine-fetch-app [LINK | FILE]
#
# Takes the download link Superlogical gives enrolled testers, or a file
# downloaded from it; without either, asks for one. The link is used once and
# neither printed nor saved.
#
# Set by the package: PINNED_BUILD, PINNED_HASH, FLAKE_REF.

src=${1-}
if [ -z "$src" ]; then
  if [ ! -t 0 ]; then
    echo "usage: rex-wine-fetch-app [LINK | FILE]" >&2
    exit 2
  fi
  read -rp "Rex for Windows download link or downloaded file: " src
fi
src=${src/#\~/$HOME}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
exe=$tmp/rexapp.exe

if [ -f "$src" ]; then
  cp "$src" "$exe"
elif [[ $src == https://* ]]; then
  echo "downloading Rex for Windows" >&2
  if ! curl -fsSL --proto '=https' -o "$exe" -- "$src"; then
    echo "rex-wine-fetch-app: the download failed (the link may have expired; get a new one)" >&2
    exit 1
  fi
else
  echo "rex-wine-fetch-app: not a file or an https:// link" >&2
  exit 2
fi

if [ "$(head -c 2 "$exe")" != MZ ]; then
  echo "rex-wine-fetch-app: that isn't a Windows program" >&2
  exit 1
fi

hash="sha256-$(openssl dgst -sha256 -binary "$exe" | base64)"
path=$(nix-store --add-fixed sha256 "$exe")

if [ "$hash" = "$PINNED_HASH" ]; then
  echo "Added Rex for Windows build $PINNED_BUILD (the pinned build) to the Nix store:"
  echo "  $path"
  echo "rex-wine can be built now."
else
  cat <<EOF
Added this Rex for Windows build to the Nix store:
  $path

It isn't the build this version of rex-wine pins (build $PINNED_BUILD). Either
update rex-wine to a version that pins it, or use it as it is:

  Home Manager:  programs.rex-wine.app.hash = "$hash";
  Package:       rex-wine.override { rex-wine-app = rex-wine-app.override { hash = "$hash"; }; }

A build rex-wine wasn't tested with may need a newer Rex server, or may not
work under Wine.
EOF
fi
echo
echo "The store keeps it while something uses it. If it's garbage-collected, run"
echo "nix run $FLAKE_REF#fetch-app again."
