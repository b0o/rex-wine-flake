# Contributing

Issues and pull requests are welcome. Keep in mind that this flake is
temporary: it will be archived once Rex has a stable public Linux client (see
[Project status](README.md#project-status)).

## Reporting problems

Say which compositor, GPU and keyboard layout you use, and include the output
of `rex-wine` and the logs in `~/.local/share/rex-wine/` (`bridge.log`,
`wineboot.log`). Check them for private links first (see below).

For performance, use the *Performance report* issue form; how it feels is
useful too. [bench/](bench/README.md) measures your setup.

## Making changes

- Run `nix fmt .` and `nix flake check` before you open a pull request.
  `nix fmt` formats Nix, Python, C and Markdown. The checks build everything
  but the app itself, run shellcheck on the launcher, check the Home Manager
  module, and run the linters and formatters below on every file.

- `nix develop` installs them as a pre-commit hook, so a commit runs them on
  the files it changes; run them on everything with `pre-commit run -a`. It
  also provides the tools and a Python with the scripts' libraries (see
  [docs/updating.md](docs/updating.md#development)).

  | Files          | Tools                      | Settings         |
  | -------------- | -------------------------- | ---------------- |
  | Nix            | alejandra, statix, deadnix |                  |
  | Python         | ruff, ty                   | `pyproject.toml` |
  | C              | clang-format               | `.clang-format`  |
  | Markdown       | rumdl                      | `.rumdl.toml`    |
  | GitHub Actions | actionlint, zizmor         |                  |

  Every file is also checked for merge-conflict markers, large files, valid
  JSON, YAML and TOML, a final newline and trailing whitespace (patches
  excepted). The hooks are configured in `dev/flake-module.nix`.

- The development tools are inputs of the `dev/` flake, with their own lock
  file, so users of this flake only lock `nixpkgs` and `flake-parts` (a
  check enforces this). Add development inputs to `dev/flake.nix`, not to
  `flake.nix`; the checks, the dev shell and the formatter are in
  `dev/flake-module.nix`.

- In a fork, change `flakeRef` in `flake.nix` to your fork, so the
  `fetch-app` command in the build error runs it.

- Use [conventional commits](https://www.conventionalcommits.org/), e.g.
  `fix(launcher): …` or `docs(readme): …`.

- Don't rebuild all of Wine: the patches only touch `win32u.so`,
  `winewayland.so` and `dwrite`, and only those are rebuilt
  ([write-up §13](docs/rex-windows-under-wine.md#13-patching-wine-without-rebuilding-all-of-it)).

- Looking for a fix for Wine's Wayland driver? Proton-GE may
  [have a patch](https://github.com/GloriousEggroll/proton-ge-custom/tree/master/patches/wine-hotfixes/wine-wayland).
  Most need adapting to our Wine, so copy what you need into
  [`pkgs/wine-wayland-patched/patches/`](pkgs/wine-wayland-patched/patches/)
  and credit the author, in the patch and in the README there.

- Test changes to the launcher, Wine or the bridge with `nix run .#gui-test`,
  and add a test for a bug you fix ([tests/gui/](tests/gui/README.md)).

- Back performance claims and settings advice with measurements: run
  [bench/](bench/README.md) before and after, and add the results to
  `bench/results/`.

- Keep the docs in step with the code. The README is for users; details go
  in [docs/](docs/).

## Respecting Superlogical's copyright

Rex and Rex for Windows are Superlogical's proprietary software. This rule
always applies, during the private beta and after it:

- **Never redistribute the app or any other Superlogical intellectual
  property.** No commit, cache, artifact or release may contain `rexapp.exe`,
  anything built from it, or Superlogical's files, text or images (such as the
  app's icon, its `default_config.ini` or its documentation). Only the patched
  Wine goes to the binary cache. Refer to Superlogical's material by hash, or
  link to it where Superlogical publishes it publicly.

  The one exception is the GUI tests' screenshots of the running app: CI may
  keep them as short-lived artifacts and show them in the pull request they
  test. Don't commit them to a branch.

## Keeping the beta's private details out

While Rex for Windows is in a private beta, its download links, the address of
its update feed and its Ed25519 update key are private. Superlogical shares the
download with members of the Rex Discord but hasn't published any of these, so
this repository mustn't either.

- **Never put them anywhere in the repository**: not in code, comments, docs,
  tests, commit messages or the git history. That includes their host names,
  the feed's file name and the update key. A leak can't be fixed with a new
  commit; it needs a history rewrite, so tell the maintainer.
- **Don't paste them into issues, pull requests or logs**, and check logs for
  them before sharing.
- **Don't hard-code them.** The scripts read them from the environment
  (`REX_WINE_FEED_URL`, `REX_WINE_UPDATE_KEY`), from CI secrets, or from the
  user's saved `feed-url`. Don't describe the feed address in more detail than
  the docs already do.
- **Keep CI's logs and secrets safe**: give the secrets only to the steps
  that need them, never use `pull_request_target` or `workflow_run` with
  them, pin actions by commit, and print only build numbers and versions
  from the update script ([docs/updating.md](docs/updating.md#automatically)).

These rules exist only because of the private beta. Once Rex for Windows is
publicly available, they can be relaxed and the machinery behind them removed
([ROADMAP.md](ROADMAP.md#lifespan)): public download links can then go in the
repository. The copyright rule above still applies.

## Build updates

New Rex for Windows builds are pinned by the `update` workflow, which opens a
pull request that changes only
[`pkgs/rex-wine-app/sources.json`](pkgs/rex-wine-app/sources.json) and the
README's badge,
[`.github/badges/rex-wine-app.json`](.github/badges/rex-wine-app.json). Copilot
reviews these following
[`.github/instructions/rex-wine-app-update.instructions.md`](.github/instructions/rex-wine-app-update.instructions.md),
and the `automerge` workflow merges them once Copilot has approved and CI has
passed ([docs/updating.md](docs/updating.md#automatically)). To pin a build by
hand, see [docs/updating.md](docs/updating.md).
