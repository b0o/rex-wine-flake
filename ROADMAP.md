# Roadmap

Things we know we want to improve. None of them block using rex-wine today.

## Lifespan

- **When Rex for Windows becomes publicly available,** drop what only exists
  because of the private beta:
  - fetch the app with a normal fixed-output download instead of
    `requireFile` and `fetch-app`;
  - remove the saved feed address, `feedTag`, the address masking and the
    history leak check;
  - publish the feed address and update key where the update script needs
    them, instead of CI secrets;
  - relax the private-details rules in [CONTRIBUTING.md](CONTRIBUTING.md)
    and [AGENTS.md](AGENTS.md).
- **When Rex has a stable public Linux client,** archive this repository and
  point users to it.

## Configuration

- **Seeded config.ini.** `initialConfig` writes a small `config.ini` once
  (vsync off). It's the simplest thing that works, but it never updates an
  existing file, and nothing checks that its keys still exist.
- **Track the app's settings in CI.** Run the app once (headless, in a
  scratch prefix) to make it write `default_config.ini`, and record its
  *setting names* (not Superlogical's file or comments, which aren't ours to
  publish), so CI flags settings that were renamed or removed, including
  ones `initialConfig` and the forced `--config:` flags use.
- **The INI format is going away.** Superlogical has said Rex for Windows
  will move to server-side Lua and JSON settings overlays for anything not
  local to the machine. When it does, `initialConfig`, `settings`,
  `defaultShell` and `palettes` need a new home, probably the server's
  `init.lua` for shared settings.

## The app

- **Authenticode check in updates.** `rex-wine-fetch-app` checks that a
  download is signed by Superlogical. The update script could run the same
  check on each build it pins, alongside the update-feed signature.
- **Remote hosts' shell.** Remote `ssh://` hosts start the remote account's
  login shell; Rex for Windows has no per-host shell setting
  ([write-up §5](docs/rex-windows-under-wine.md#5-shells-and-sessions)).
- **ssh's error messages** go to the launcher's log, not the app's dialog
  ([§12.2](docs/rex-windows-under-wine.md#122-making-the-linux-ssh-usable-from-windows)).

## Wine

- **Offer the Wayland patches upstream** (monitors, modifiers, AltGr). Until
  they land, re-check them on every Wine Staging update. The touchpad patch is
  Proton-GE's; drop it once Wine has
  [its own](https://gitlab.winehq.org/wine/wine/-/merge_requests/4809).
- **Tiled (partial) rendering** needs real DirectComposition support in Wine
  or DXVK ([§9.2](docs/rex-windows-under-wine.md#92-tiled-partial-rendering-and-directcomposition)).

## Testing

- **More environments.** Only niri, NVIDIA and a US layout were tested. Wanted:
  GNOME, KDE, Sway and Hyprland; AMD and Intel GPUs; fractional and per-monitor
  scaling; the X11 driver; layouts with a real AltGr.
- **More GUI tests** ([tests/gui/](tests/gui/README.md)): several monitors,
  `ssh://` hosts, links and files, and compositors other than sway.
