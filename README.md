# rex-wine

Run Superlogical's [Rex](https://www.superlogical.com/rex) for Windows client
on Linux under Wine, backed by your native Linux Rex server.

Rex has a native Linux server but no Linux GUI client yet. This flake runs the
unmodified Windows app under a lightly patched Wine and connects it to the
Rex server already running for you. Your sessions, shells and `init.lua` all
live on the Linux side, and the Windows app is just the GUI.

- One command, `rex-wine`, prepares a Wine prefix, starts a small bridge to
  your server's socket, and starts the app. When you close the last window,
  Wine stops too.
- Native Wayland by default, with fixes to Wine's Wayland driver for several
  monitors, rotated monitors, maximized windows and virtual keyboards (such as
  `wtype`).
- DXVK for rendering, so it uses about 6% of one CPU core when idle.
- `ssh://` remote hosts work through your Linux `ssh`.
- A Home Manager module with options for the settings that matter.

> [!NOTE]
> This is an unofficial community project, not made or supported by
> Superlogical. Rex for Windows is alpha software; expect rough edges.

## Contents

- [Requirements](#requirements)
- [Getting Rex for Windows](#getting-rex-for-windows)
- [Quick start](#quick-start)
- [Options](#options)
- [How it works](#how-it-works)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Updating](#updating)
- [Licensing](#licensing)

## Requirements

- **x86_64 Linux** with Nix (flakes enabled).
- **A Rex server running on the same machine**, at least as new as the build
  this flake pins (currently `1.0.2-preview.3`; see `server` in
  [`sources.json`](pkgs/rex-wine-app/sources.json)). See
  [Installing on Linux](https://www.superlogical.com/rex/docs/linux/installation.md).
  `rex-wine` connects to `$XDG_RUNTIME_DIR/rex/server.sock` by default.
- **Working Vulkan drivers** for DXVK. Otherwise, switch to WineD3D
  (`renderer = "wined3d"`), which is much slower.
- **A Wayland compositor**, or X11 with `driver = "x11"`. Development and
  testing used niri with an NVIDIA GPU; see
  [Known limitations](#known-limitations).
- **Access to the Rex for Windows alpha** ([below](#getting-rex-for-windows)).

## Getting Rex for Windows

Rex for Windows is in alpha and available to testers who enroll. Enrollment
instructions are in the [Rex Discord](https://www.superlogical.com/rex/docs/community/discord.md).
Once you're enrolled, Superlogical lets you download the newest build.

Because the download is private, this flake doesn't download the app itself.
You add the file to your Nix store once, and the package uses it from there:

```sh
nix run github:b0o/rex-wine-flake#fetch-app
```

It asks for your download link or a file you've already downloaded. It uses
the link once and doesn't save it.

- **If your download is the build this flake pins,** you're done.
- **If it's a newer build,** `fetch-app` prints its hash. You can then wait
  for this flake to pin that build, or use yours now with
  [`programs.rex-wine.app.hash`](#options).

Repeat this when the flake moves to a new build, or if Nix's garbage collector
removes the file while nothing uses it.

## Quick start

### Try it

```sh
nix run github:b0o/rex-wine-flake#fetch-app   # once, see above
nix run github:b0o/rex-wine-flake
```

The first start takes about half a minute while Wine creates its prefix in
`~/.local/share/rex-wine`, and opens on Rex's *Get Started* page. You don't
need to allow unfree packages: the flake allows only the Rex app in its own
nixpkgs.

### With Home Manager

```nix
# flake.nix
{
  inputs.rex-wine = {
    url = "github:b0o/rex-wine-flake";
    inputs.home-manager.follows = "home-manager";
    # Optional; the Wine patches are tested against the nixpkgs this flake locks.
    # inputs.nixpkgs.follows = "nixpkgs";
  };
}
```

```nix
# your Home Manager configuration
{ inputs, ... }: {
  imports = [ inputs.rex-wine.homeManagerModules.default ];

  programs.rex-wine = {
    enable = true;
    defaultShell = "zsh";   # bash by default
  };
}
```

This installs `rex-wine` along with a desktop entry, "Rex (Windows)". The
window's app ID / class is `rexapp.exe`, for compositor window rules.

With `inputs.nixpkgs.follows`, Nix rebuilds the two patched Wine libraries
against your nixpkgs' Wine. That takes about 80 seconds, not a full Wine
build. It only works if the patches still apply to that Wine.

### As a package or overlay

`packages.x86_64-linux.rex-wine` is the launcher with the defaults. Change its
options with `.override { driver = "x11"; defaultShell = "fish"; }`; the
arguments match the options below. `overlays.default` adds `rex-wine`,
`rex-wine-app`, `rex-wine-fetch-app`, `wine-wayland-patched` and
`rexWinePackages`. With the overlay, your nixpkgs has to allow the unfree
`rexapp.exe`, `rex-wine-app` and `rex-wine`.

## Options

All options are under `programs.rex-wine`.

| Option | Default | Description |
| --- | --- | --- |
| `enable` | `false` | Install `rex-wine`. |
| `package` | this flake's `rex-wine` | The base package. The options below override it. |
| `finalPackage` | read-only | The package with the options applied. |
| `defaultShell` | `"bash"` | The shell new terminals run, by its name on your `PATH`. `rex-wine` makes it visible to the app, lists it, and forces `default_shell` to it. The Settings page can't change it while this is set. `null` leaves it to `config.ini`. |
| `windowsCommands` | `[]` | More programs that `config.ini`'s shells use. The app only starts a shell it can see on the Windows side, so these are linked into the prefix as `<name>.exe`. |
| `driver` | `"wayland"` | Wine's display driver: `"wayland"` (native, patched) or `"x11"` (through Xwayland). |
| `settings` | `{}` | Rex for Windows settings forced with `--config:` flags on every start, e.g. `{ "client.label" = "laptop"; }`. They win over `config.ini` and the Settings page. |
| `initialConfig` | vsync off | `config.ini`'s contents if none exists yet. Written once; the app owns the file afterwards. |
| `appDir` | `null` | Keep the app's folder (`config.ini`, palettes, data) outside the Wine prefix, e.g. `"${config.xdg.configHome}/rex-wine"`, so it survives deleting the prefix. A folder already in the prefix is moved aside, not deleted. |
| `palettes` | `{}` | Color palettes for the app, as attribute sets of palette keys, ini text or paths. Select one with the app's `dark_theme_color_palette` setting. |
| `serverSocket` | `null` | The Rex server's socket. `null` is `$XDG_RUNTIME_DIR/rex/server.sock`. |
| `renderer` | `"dxvk"` | `"dxvk"` (Vulkan) or `"wined3d"` (OpenGL, about ten times the CPU). |
| `hideMaximized` | `true` | Hide the maximized state from the app, so a maximized window doesn't lay out under your bar. |
| `bundledFonts` | `true` | Give the app its default fonts: Cascadia Mono for terminals, and Inter Variable in place of Segoe UI. Without them, the app draws no text unless `config.ini` names fonts you have installed. |
| `wineDebug` | `"-all"` | Default `WINEDEBUG`. |
| `ssh.disableMultiplexing` | `true` | With `programs.ssh.enable`, add an ssh config block, before all others, that turns off `ControlMaster` for ssh started from Wine. Needed for `ssh://` hosts. |
| `app.hash`, `app.version` | `null` | Use a Rex for Windows build other than the pinned one (see [Getting Rex for Windows](#getting-rex-for-windows)). |

These rex-wine settings are always forced:
- the app's own updater is off, since Nix manages the version;
- the Windows shells (cmd, PowerShell, WSL) are hidden, since the Linux server
  can't run them;
- the tray icon is off. To turn it back on, set
  `settings."win32.show_tray_icon" = true`.

For everything else, use the app's Settings page or edit `config.ini`. It's in
`~/.local/share/rex-wine/prefix/drive_c/users/$USER/AppData/Local/Superlogical/Rex/`,
or in `appDir` if you set that. The app reloads it immediately.

### Environment variables

Each of these overrides one start of `rex-wine`:

| Variable | Effect |
| --- | --- |
| `REX_WINE_DRIVER` | `wayland` or `x11` |
| `REX_WINE_SOCKET` | Rex server socket path |
| `REX_WINE_WINED3D` | `1`: WineD3D, `0`: DXVK |
| `REX_WINE_SHOW_MAXIMIZED` | `1`: don't use the `normaliz.dll` proxy, `0`: use it |
| `WINEDEBUG`, `DXVK_LOG_LEVEL` | Wine and DXVK logging |

`rex-wine --stop` stops this prefix's Wine. `rex-wine --wine <args>` runs
another program in the prefix. Other arguments are passed to the app.

### ssh config without Home Manager's `programs.ssh`

If you write `~/.ssh/config` yourself and use `ControlMaster`, put this at the
top so `ssh://` hosts work:

```
Match exec "test -n \"$WINEPREFIX\""
  ControlMaster no
  ControlPath none
```

### Optional: ntsync

Wine 11 uses the kernel's NT synchronization driver when `/dev/ntsync` is
readable. Enabling it is harmless, but the write-up measured no difference in
Rex's CPU use. On NixOS:

```nix
boot.kernelModules = [ "ntsync" ];
services.udev.extraRules = ''KERNEL=="ntsync", MODE="0644"'';
```

## How it works

| Part | What it does |
| --- | --- |
| `rexapp.exe` | Superlogical's signed app, unmodified. |
| Patched Wine | Wine Staging from nixpkgs, with fixes to its Wayland driver for monitors, maximized windows and keyboard modifiers. Only the two libraries the patches touch are rebuilt; the rest is nixpkgs' cached Wine. |
| DXVK | Direct3D 11 on Vulkan. |
| `rex-bridge.exe` | Serves the named pipe where the app looks for its local server, and relays it to your Linux server's Unix socket. |
| `normaliz.dll` proxy | Hides the "maximized" state from the app, so it lays out in its window, not in the whole monitor. |
| `ssh.exe` (`unix-exec`) | Runs your Linux `ssh` for `ssh://` hosts, relaying its input and output. |
| Shell links | Make your Linux shell visible to the app as `C:\windows\system32\<name>.exe`, which it checks before starting terminals. The Linux server runs the real shell. |
| Fonts | Cascadia Mono and Inter Variable (for Segoe UI) from nixpkgs, made visible to Wine through fontconfig, so the app's default fonts exist. |
| `rex-wine` | Keeps the prefix in step with Wine and DXVK, links the parts above in on every start, starts the bridge and then the app, and stops Wine when the last window closes. Stopping Wine lets the next start pick up monitor changes. |

The full story, with what each part fixes, measurements, pitfalls and testing
techniques, is in [docs/rex-windows-under-wine.md](docs/rex-windows-under-wine.md).

## Known limitations

- **Tested on one setup:** niri, NVIDIA, a US keyboard layout. Not tested:
  - GNOME, KDE, Sway or Hyprland;
  - AMD or Intel GPUs;
  - fractional scaling;
  - the X11 driver, beyond CPU use;
  - layouts with a real AltGr.

  Reports are welcome.
- **Partial (tiled) rendering isn't used.** Wine has no working
  DirectComposition with DXVK, so the app presents full frames. It's still
  light: about 6% of a core when idle.
- **Remote hosts start the remote account's login shell.** The app has no
  per-host shell setting.
- **ssh errors don't reach the app.** When an `ssh://` host fails, ssh's own
  message (such as "Permission denied") is in `rex-wine`'s output, not in the
  app's dialog. ssh runs with `BatchMode`, so keys must come from an agent or
  be unencrypted, and `rex` must be on the remote host's non-interactive
  `PATH`.
- **Monitor layout is read at startup.** After plugging in or rearranging
  monitors, close every Rex window so Wine restarts.
- **Different actions from other clients.** The app's action list differs
  from other Rex clients'. If you share a server `init.lua` with other
  clients, see
  [the write-up, §11](docs/rex-windows-under-wine.md#11-key-bindings-when-several-clients-share-one-server).
- **Harmless log messages:** `couldn't update the taskbar jump list`, and
  DXVK reporting an NVIDIA GPU as AMD.

## Troubleshooting

Logs and state are in `~/.local/share/rex-wine/`: `bridge.log`,
`wineboot.log` and the prefix. The app's and Wine's own output goes to
`rex-wine`'s stderr. Run it from a terminal to see it.

| Problem | Try |
| --- | --- |
| Build fails: *Rex for Windows … isn't in the Nix store yet* | Run `fetch-app` ([above](#getting-rex-for-windows)). |
| *no Rex server at …* | Start your Rex server (`rex server status`), or set `serverSocket` / `REX_WINE_SOCKET`. |
| *the bridge didn't start* | See `bridge.log`. Run `rex-wine --stop` and try again. |
| New tabs fail, or try to run PowerShell | `defaultShell` (or the program `config.ini` names) must be on your `PATH`. `rex-wine` prints a warning when it isn't. |
| Black or empty window, or a crash at start | Check Vulkan (`vulkaninfo`), then try `REX_WINE_WINED3D=1 rex-wine`. |
| The bottom of a maximized window is under the bar | Make sure `hideMaximized` is on. `WINEDEBUG=+loaddll` shows whether the native `normaliz.dll` loaded. |
| Windows open on the wrong monitor or at the wrong size | Close all Rex windows (or run `rex-wine --stop`) and start again. Try `REX_WINE_DRIVER=x11` to compare. |
| Shortcuts sent by `wtype` or paste tools arrive without modifiers | That's the Wayland driver bug the patch fixes. Check that you're on the Wayland driver with this flake's Wine. |
| `ssh://` host: *ssh tunnel failed … exit status 0* | Connection sharing: see `ssh.disableMultiplexing`. |
| `ssh://` host: other failures | Check `rex-wine`'s stderr for ssh's message. Try `ssh -o BatchMode=yes user@host rex server status`. |
| No text at all, or *"… isn't installed or can't render text"* in the log | Keep `bundledFonts` on, or set `font_family` / `ui_font_family` to fonts you have installed (check with `fc-list`). |
| Bold UI text shows as boxes | Wine can't draw bold faces from `.ttc` font collections. Use a `.ttf` or variable font (e.g. "Inter Variable"). |
| Settings changes don't stick | It's set in `settings` (forced) or by `defaultShell`. |
| Start over | `rex-wine --stop; rm -rf ~/.local/share/rex-wine/prefix`. This also deletes the app's settings unless you set `appDir`. |

To test without touching your everyday setup, run with a scratch
`XDG_DATA_HOME` and a distinct `settings."client.label"`. See
[the write-up, §15](docs/rex-windows-under-wine.md#15-testing-techniques-that-worked).

## Updating

Update the flake input (`nix flake update rex-wine`) to get newer Rex for
Windows builds, Wine and fixes. Then run `fetch-app` again if the pinned build
changed. Maintainers: see [docs/updating.md](docs/updating.md) and
[ROADMAP.md](ROADMAP.md).

## Licensing

- **This repository's own code and docs:** [MIT](LICENSE).
- **The Wine patches** in [`pkgs/wine-wayland-patched/patches`](pkgs/wine-wayland-patched/patches):
  LGPL-2.1-or-later, like Wine.
- **Rex for Windows** is Superlogical's proprietary software and is not
  included here. You download it yourself from Superlogical, and this flake
  only refers to it by hash. "Rex" and "Superlogical" belong to their owners.
