# Pins a Rex for Windows build from Superlogical's update feed in
# pkgs/rex-wine-app/sources.json, after checking its size and its Ed25519
# signature the way the app's own updater does.
#
#   nix run .#update [-- BUILD]     pin the newest build, or BUILD
#   nix run .#update -- --check     only report whether a newer build exists
#   nix run .#update -- --fetch     add the pinned build to the Nix store
#
# Run it in a checkout of this repository. The feed's address and the update
# key are private, so they come from the environment, never from the repo:
#
#   REX_WINE_FEED_URL    the update feed's address
#   REX_WINE_UPDATE_KEY  Superlogical's Ed25519 update key, base64
#
# Nothing it prints contains either, or a download link.

mode=update
build_arg=
case ${1-} in
--check) mode=check ;;
--fetch) mode=fetch ;;
--help | -h)
  echo "usage: update [BUILD | --check | --fetch]  (needs REX_WINE_FEED_URL and REX_WINE_UPDATE_KEY)"
  exit 0
  ;;
"") ;;
*) build_arg=$1 ;;
esac

root=$(git rev-parse --show-toplevel 2>/dev/null) || {
  echo "update: run this in a checkout of rex-wine-flake" >&2
  exit 1
}
sources=$root/pkgs/rex-wine-app/sources.json
[ -f "$sources" ] || {
  echo "update: $sources is missing" >&2
  exit 1
}

feed=${REX_WINE_FEED_URL-}
key=${REX_WINE_UPDATE_KEY-}
if [ -z "$feed" ]; then
  echo "update: set REX_WINE_FEED_URL to the update feed's address" >&2
  exit 1
fi
if [ "$mode" != check ] && [ -z "$key" ]; then
  echo "update: set REX_WINE_UPDATE_KEY to Superlogical's update key" >&2
  exit 1
fi

# Keep the addresses out of CI logs.
mask() {
  if [ -n "${GITHUB_ACTIONS-}" ]; then echo "::add-mask::$1"; fi
}
host() { sed -E 's|^[a-z]+://([^/:]+).*|\1|' <<<"$1"; }
mask "$feed"
mask "$(host "$feed")"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if ! curl -fsSL --proto '=https' -o "$tmp/feed.xml" -- "$feed"; then
  echo "update: couldn't read the update feed" >&2
  exit 1
fi
field() { xmlstarlet sel -t -v "$item/$1" "$tmp/feed.xml"; }

pinned=$(jq -r .build "$sources")
item="//item[1]"
newest=$(field "*[local-name()='version']")

if [ "$mode" = check ]; then
  if [ "$newest" -gt "$pinned" ]; then
    echo "build $newest is available (pinned: $pinned)"
    if [ -n "${GITHUB_OUTPUT-}" ]; then echo "newer=$newest" >>"$GITHUB_OUTPUT"; fi
  else
    echo "build $pinned is the newest"
  fi
  exit 0
fi

if [ "$mode" = fetch ]; then
  build=$pinned
elif [ -n "$build_arg" ]; then
  build=$build_arg
else
  build=$newest
fi
item="//item[*[local-name()='version']='$build']"
if [ -z "$(field "*[local-name()='version']")" ]; then
  echo "update: the feed has no build $build" >&2
  exit 1
fi

if [ "$mode" = update ] && [ "$build" = "$pinned" ]; then
  echo "build $build is already pinned"
  exit 0
fi

version=$(field "*[local-name()='shortVersionString']")
url=$(field enclosure/@url)
length=$(field enclosure/@length)
signature=$(field "enclosure/@*[local-name()='edSignature']")
# The Rex release the build was made from, the oldest server it supports.
server=$(field description | grep -oE 'Rex [0-9]+\.[0-9]+\.[0-9]+[^ <]*' | head -1 | cut -d' ' -f2 || true)
mask "$url"
mask "$(host "$url")"

# Neither address may ever be committed.
for h in "$(host "$feed")" "$(host "$url")"; do
  if git -C "$root" grep -qiF -- "$h"; then
    echo "update: the repository contains a private host name; remove it before going on" >&2
    exit 1
  fi
done

echo "downloading build $build"
curl -fsSL --proto '=https' -o "$tmp/rexapp.exe" -- "$url" || {
  echo "update: the download failed" >&2
  exit 1
}
[ "$(stat -c %s "$tmp/rexapp.exe")" = "$length" ] || {
  echo "update: build $build's size doesn't match the feed" >&2
  exit 1
}
{
  printf '\x30\x2a\x30\x05\x06\x03\x2b\x65\x70\x03\x21\x00'
  base64 -d <<<"$key"
} >"$tmp/key.der"
base64 -d <<<"$signature" >"$tmp/sig"
openssl pkeyutl -verify -pubin -keyform DER -inkey "$tmp/key.der" -rawin \
  -in "$tmp/rexapp.exe" -sigfile "$tmp/sig" >/dev/null || {
  echo "update: build $build is not signed with Superlogical's update key; don't use it" >&2
  exit 1
}
hash="sha256-$(openssl dgst -sha256 -binary "$tmp/rexapp.exe" | base64)"

if [ "$mode" = fetch ]; then
  if [ "$hash" != "$(jq -r .hash "$sources")" ]; then
    echo "update: build $build's hash doesn't match sources.json" >&2
    exit 1
  fi
  nix-store --add-fixed sha256 "$tmp/rexapp.exe"
  exit 0
fi

# The normaliz.dll proxy needs the app to import these.
imports() {
  objdump -p "$tmp/rexapp.exe" | awk -v dll="$1" '
    /DLL Name:/ { cur = tolower($3) }
    cur == tolower(dll) && NF >= 4 && $1 ~ /^[0-9a-f]+$/ { print $NF }'
}
missing=()
for f in IdnToAscii IdnToUnicode; do
  imports Normaliz.dll | grep -qx "$f" || missing+=("Normaliz.dll!$f")
done
for f in IsZoomed GetWindowPlacement GetWindowLongW GetWindowLongPtrW RegisterClassExW; do
  imports USER32.dll | grep -qx "$f" || missing+=("USER32.dll!$f")
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "update: build $build no longer imports what the normaliz.dll proxy relies on: ${missing[*]}" >&2
  echo "update: the proxy (pkgs/rex-normaliz-proxy) needs another way in; see docs/" >&2
  exit 1
fi

jq --argjson build "$build" --arg version "$version" --arg server "$server" \
  --arg hash "$hash" --arg signature "$signature" \
  '.build = $build | .version = $version | .server = $server | .hash = $hash | .signature = $signature' \
  "$sources" >"$tmp/sources.json"
mv "$tmp/sources.json" "$sources"
echo "pinned build $build (version $version, needs Rex server $server or newer)"
if [ -n "${GITHUB_OUTPUT-}" ]; then
  {
    echo "build=$build"
    echo "version=$version"
    echo "server=$server"
  } >>"$GITHUB_OUTPUT"
fi
