# Updating

How the pinned Rex for Windows build, nixpkgs (Wine, DXVK) and the Wine
patches are kept up to date. This is for maintainers; users only update the
flake input.

## Rex for Windows builds

The app's own updater is off; `pkgs/rex-wine-app/sources.json` pins the build:

| Field | Meaning |
| --- | --- |
| `channel` | The update channel the build came from. |
| `build`, `version` | The build number and version (e.g. 822, `0.1.1`). |
| `server` | The Rex release the build was made from: the oldest server it supports. |
| `hash` | The SRI hash of the executable; `rex-wine-app` requires exactly this file. |
| `signature` | Its Ed25519 signature from the update feed, as a record. |

The feed's address, the download links and Superlogical's update key are
private and are never committed. The update script reads them from the
environment, prints none of them, and refuses to continue if the repository
contains either private host name.

### Automatically

The `update` workflow runs daily. With the `REX_WINE_FEED_URL` and
`REX_WINE_UPDATE_KEY` repository secrets it pins the newest build and opens a
pull request, which the `ci` workflow builds (including the real app, fetched
with the same secrets). Review the
[Windows changelog](https://www.superlogical.com/rex/changelog?platform=windows)
entries since the previous build and the minimum server before merging.

### By hand

```sh
export REX_WINE_FEED_URL=…  REX_WINE_UPDATE_KEY=…   # from a password manager, not a file in the repo
nix run .#update -- --check        # is there a newer build?
nix run .#update                   # pin the newest build (or: nix run .#update -- 830)
nix run .#update -- --fetch        # add the pinned build to the Nix store
nix build .#rex-wine
```

`update` downloads the build, checks its size and Ed25519 signature against
the feed, checks that it still imports what the `normaliz.dll` proxy relies
on, and rewrites `sources.json`. Commit as
`chore(app): update to build <N>`, with the changelog entries in the
description.

### Stop and ask

- A signature or size mismatch. Never pin such a build.
- The import check fails: the proxy needs another way in (see
  [the write-up, §7.4](rex-windows-under-wine.md#74-maximized-windows-the-work-area-problem-and-the-normalizdll-proxy)).
- The app stops starting under Wine, or the bridge no longer connects (the
  pipe name or protocol changed): that's a code change, not an update.
- `config.ini` warns about unknown settings that `initialConfig` or the forced
  settings use.

### Verify

- `nix build .#rex-wine` (after `--fetch`).
- Start it against a Rex server at least as new as `server`: a window opens,
  `rex client ls` shows it, a new tab runs the default shell, and text in the
  UI and terminal renders.

## nixpkgs (Wine and DXVK)

`nix flake update nixpkgs`, then `nix build .#wine-wayland-patched`. Only
`win32u.so` and `winewayland.so` rebuild (about 80 seconds); everything else
comes from the binary cache. If the patches no longer apply on top of Wine
Staging, rebase them in `pkgs/wine-wayland-patched/patches/`, keeping them to
those two libraries. Then smoke-test on Wayland, ideally with several
monitors, as in [the write-up, §15](rex-windows-under-wine.md#15-testing-techniques-that-worked).

Wine's prefix is updated (`wineboot -u`) on the first start after Wine
changes, so users see a short delay once.

## Development

`nix develop` provides ruff, ty and a Python with the scripts' libraries.
`nix flake check` (and CI) runs `ruff check`, `ruff format --check` and
`ty check`, configured in `pyproject.toml`; warnings fail too.

```sh
nix develop -c ruff format .
nix develop -c ruff check --fix .
nix develop -c ty check
```
