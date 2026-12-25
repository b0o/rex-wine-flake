# Updating

How the pinned Rex for Windows build, nixpkgs (Wine, DXVK) and the Wine
patches are kept up to date. This is for maintainers; users only update the
flake input.

## Rex for Windows builds

The app's own updater is off; `pkgs/rex-wine-app/sources.json` pins the build.
Its top-level fields describe the pinned build, and `history` lists every
other build seen, newest first, with the same fields (except `channel`):

| Field | Meaning |
| --- | --- |
| `channel` | The update channel the build came from. |
| `build`, `version` | The build number and version (e.g. 822, `0.1.1`). |
| `server` | The Rex release the build was made from, i.e. the version of the Windows server bundled in the app. rex-wine never runs that server, and the app also works with older Linux servers, minus newer features. |
| `hash` | The SRI hash of the executable; `rex-wine-app` requires exactly this file. |
| `signature` | Its Ed25519 signature from the update feed, as a record. |
| `feedTag` | An HMAC of the feed address inside the app, keyed with a digest of the file; `fetch-app` uses it to find and save the address. |
| `fullVersion` | The version in the [Windows changelog](https://www.superlogical.com/rex/changelog?platform=windows) entry that names the build (e.g. `0.1.1-preview.59`). |
| `released` | When the feed published the build, in UTC. |

The history lets `fetch-app` recognise any known build by its hash, and find
the feed address in it by its `feedTag`. Each update records every new build
since the pinned one, not just the newest. `nix run .#update -- --backfill`
records every build the feed still lists that the history lacks (the feed
keeps about the last 15); merge such a pull request yourself, as `automerge`
only accepts newer builds.

The update script also writes `.github/badges/rex-wine-app.json`, which the
README's badge reads through shields.io (e.g. *0.1.1-preview.59 (Dec 18)*).
It doesn't add a build until the changelog lists it.

The feed's address, the download links and Superlogical's update key are
private and are never committed. The update script reads them from the
environment, prints none of them, and refuses to continue if the repository
contains either private host name.

### Automatically

The `update` workflow runs hourly. With the `REX_WINE_FEED_URL` and
`REX_WINE_UPDATE_KEY` repository secrets it pins the newest build, builds it
and opens a pull request; while that pull request already pins the newest
build, runs do nothing. With `REX_WINE_PR_TOKEN`, the `ci` workflow builds the
pull request too.

Copilot reviews the pull request, following
[the review instructions](../.github/instructions/rex-wine-app-update.instructions.md).
The `update` workflow requests the review with `REX_WINE_PR_TOKEN` after
every push to the pull request; without that token, request it by hand. The
`main` ruleset doesn't request Copilot's review, so other pull requests,
including ones from forks, only get one when a maintainer requests it.
Copilot's approval
counts toward the ruleset's one required approval only on pull requests that
change nothing but `sources.json` and the badge (the file paths under
Copilot → Code review in the repository's settings). Once Copilot has
approved the head commit and the `check`, `app` and `gui` jobs have passed, the
`automerge` workflow squash-merges it. It runs every 15 minutes, after each
`ci` run and after reviews by people (Copilot's reviews don't start
workflows), and it merges with its own token, so the ruleset still applies.
Before merging,
[`scripts/automerge.py`](../scripts/automerge.py) checks, from the GitHub API
and never the pull request's checkout, that:

- the pull request is from `update/rex-wine-app` in this repository, opened by
  the repository's owner, against `main`, isn't a draft, and is up to date
  with `main`;
- it changes only `sources.json` and the badge; `sources.json` has the
  expected keys and formats and the same channel; every build `main` records
  is still there, unchanged; the new pinned build is newer, and any other new
  builds in `history` come between it and the old one; the badge matches it
  exactly;
- its title names that build, and no review requests changes.

If any of that fails, it leaves the pull request for you. Then review the
[Windows changelog](https://www.superlogical.com/rex/changelog?platform=windows)
entries since the previous build before merging.

The ruleset only merges pull requests that are up to date with `main`, so CI
has tested exactly what `main` becomes. If `main` moves on while an update
pull request is open, `automerge` starts the `update` workflow, which rebuilds
the pull request on top of `main` with `REX_WINE_PR_TOKEN` (pushes with the
workflow's own token wouldn't start CI). That push dismisses Copilot's
approval; the workflow requests Copilot's review again, and CI runs again.

GitHub doesn't start workflows for pushes made with a workflow's own token, so
after merging, `automerge` starts the `ci` workflow on `main` itself, for
`main`'s status and the CI badge. That run doesn't push to the binary cache,
which build updates don't need, since the patched Wine doesn't change.

Only the `ci` workflow's check job uses the public `rex-wine` Cachix cache.
It pulls from it, and on pushes to `main` with the `CACHIX_AUTH_TOKEN` secret
pushes the patched Wine (`.#wine-wayland-patched`, whose closure is Wine and
nixpkgs) and nothing else. The jobs with the app or the feed secrets don't
use the cache: whoever holds the token could replace what they'd run. Keep it
that way, and never use the action's automatic push.

Keep the secrets and the logs safe:

- Only the steps that need the feed secrets get them, and actions are pinned
  by commit; update a pin by its release's commit, after reading the change.
- The update script only requests `https` addresses on `superlogical.com`,
  follows redirects only there, and checks every feed value it uses (build,
  version, server, size, signature, download) before printing or writing it.
- It masks the feed and download addresses, their hosts and paths, and in CI
  reports unexpected errors by type only, without a traceback. Keep new
  output to build numbers and versions.
- The workflows run on `push`, `pull_request` and `schedule`, so code from
  forks never gets the secrets. Never use `pull_request_target` or
  `workflow_run` with these secrets.

### By hand

```sh
export REX_WINE_FEED_URL=…  REX_WINE_UPDATE_KEY=…   # from a password manager, not a file in the repo
nix run .#update -- --check        # is there a newer build?
nix run .#update                   # pin the newest build and add it to the Nix store
nix run .#update -- 830            # pin build 830, even if it's older
nix run .#update -- --fetch        # add the pinned build to the Nix store
nix build .#rex-wine
```

`update` downloads the build, checks its size and Ed25519 signature against
the feed, checks that it still imports what the `normaliz.dll` proxy relies
on, checks that its default `config.ini` still has every setting rex-wine
forces or seeds (`pkgs/rex-wine/forced-settings.json` and
`initial-config.ini`), checks that the feed address
inside the app is `REX_WINE_FEED_URL` or redirects to it (an address, or
redirect, off `superlogical.com` is never requested), rewrites
`sources.json` and adds the build to the Nix store.
Without a build number it never goes back to an older build.

If a build renames a forced or seeded setting, `update` fails and names it.
Put the new key in `forced-settings.json` or `initial-config.ini`; if it's
an updater key, move the old one to `updaterOlderBuilds`, so older builds
(via `app.hash`) keep the updater off too. The app reports keys it doesn't
know (`--config: unknown setting`) on stderr, which is harmless. Commit as
`chore(app): update to build <N>`, with the changelog entries in the
description.

### Stop and ask

- A signature or size mismatch. Never pin such a build.
- A malformed feed value (version, server, size, signature, release date, or
  a download that isn't `https` on `superlogical.com`): the feed changed
  format or was tampered with.
- The changelog's version for the build doesn't start with the feed's
  version, or the changelog hasn't listed a build for a long time: the
  changelog's format may have changed (the script looks for an anchor
  `windows-<version>` and "Build <N>" in its entry).
- The feed address inside the app doesn't lead to `REX_WINE_FEED_URL`: the
  feed has probably moved. Look at the address in the new build (for example
  with `strings`), and if it's Superlogical's, update the
  `REX_WINE_FEED_URL` secret and run the workflow again.
- The import check fails: the proxy needs another way in (see
  [the write-up, §7.4](rex-windows-under-wine.md#74-maximized-windows-the-work-area-problem-and-the-normalizdll-proxy)).
- The app stops starting under Wine, or the bridge no longer connects (the
  pipe name or protocol changed): that's a code change, not an update.
- `config.ini` warns about unknown settings that `initialConfig` or the forced
  settings use.

### Verify

- `nix run .#gui-test` (after `--fetch`) runs the app in a headless compositor
  and tests its GUI, as CI does ([tests/gui/](../tests/gui/README.md)).
- `nix build .#rex-wine` (after `--fetch`).
- Start it against a Rex server at least as new as `server`: a window opens,
  `rex client ls` shows it, a new tab runs the default shell, and text in the
  UI and terminal renders.

## nixpkgs (Wine and DXVK)

`nix flake update nixpkgs`, then `nix build .#wine-wayland-patched`. Only
`win32u.so`, `winewayland.so` and `dwrite` rebuild (about 90 seconds);
everything else comes from the binary cache. If the patches no longer apply on
top of Wine Staging, rebase them in `pkgs/wine-wayland-patched/patches/`,
keeping them to those libraries. Then smoke-test on Wayland, ideally with
several monitors, as in [the write-up, §15](rex-windows-under-wine.md#15-testing-techniques-that-worked).

Wine's prefix is updated (`wineboot -u`) on the first start after Wine
changes, so users see a short delay once.

## Development inputs

Home Manager (for its check) and git-hooks.nix (the linters) are inputs of
`dev/flake.nix`, locked in `dev/flake.lock`, so users don't lock them. Update
them with `nix flake update --flake ./dev`. Its `nixpkgs` only supplies the
linters; keep it on the same revision as the main lock to avoid a second
nixpkgs:

```sh
nix flake update --flake ./dev \
  --override-input nixpkgs "github:nixos/nixpkgs/$(jq -r .nodes.nixpkgs.locked.rev flake.lock)"
```

## Development

`nix develop` provides ruff, ty and a Python with the scripts' libraries, and
installs the pre-commit hook that runs them (see
[CONTRIBUTING.md](../CONTRIBUTING.md#making-changes)). `nix flake check` (and
CI) runs `ruff check`, `ruff format` and `ty check`, configured in
`pyproject.toml`; warnings fail too.

```sh
nix fmt .            # runs ruff format and ruff check --fix, among others
nix develop -c ty check
```
