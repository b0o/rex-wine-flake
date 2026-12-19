# Roadmap

Things we know we want to improve. None of them block using rex-wine today.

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

- **Authenticode check.** `rex-wine-fetch-app` only checks the hash against
  the pin. Checking the executable's Authenticode signature (e.g. with
  `osslsigncode`) would let it vouch for builds newer than the pin too.
- **Remote hosts' shell.** Remote `ssh://` hosts start the remote account's
  login shell; Rex for Windows has no per-host shell setting
  ([write-up §5](docs/rex-windows-under-wine.md#5-shells-and-sessions)).
- **ssh's error messages** go to the launcher's log, not the app's dialog
  ([§12.2](docs/rex-windows-under-wine.md#122-making-the-linux-ssh-usable-from-windows)).

## Wine

- **Offer the Wayland patches upstream** (monitors, modifiers, AltGr). Until
  they land, re-check them on every Wine Staging update.
- **Tiled (partial) rendering** needs real DirectComposition support in Wine
  or DXVK ([§9.2](docs/rex-windows-under-wine.md#92-tiled-partial-rendering-and-directcomposition)).

## Testing

- **More environments.** Only niri, NVIDIA and a US layout were tested. Wanted:
  GNOME, KDE, Sway and Hyprland; AMD and Intel GPUs; fractional and per-monitor
  scaling; the X11 driver; layouts with a real AltGr.
- **An automated smoke test** in a headless compositor (e.g. a nested niri or
  Weston) with a throwaway Rex server.
