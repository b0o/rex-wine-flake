# 🦎 Rex Wine Flake

**Run the official Rex Windows client on Linux!**

[![CI](https://github.com/b0o/rex-wine-flake/actions/workflows/ci.yml/badge.svg)](https://github.com/b0o/rex-wine-flake/actions/workflows/ci.yml)
[![Rex Windows client](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fb0o%2Frex-wine-flake%2Fmain%2F.github%2Fbadges%2Frex-wine-app.json)](https://www.superlogical.com/rex/changelog?platform=windows)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A Nix flake for Superlogical's [Rex](https://www.superlogical.com/rex) for Windows client
on Linux, under Wine, connected to the Rex server on your Linux machine.

![Rex for Windows on a Linux desktop, showing its own Wine processes](https://github.com/user-attachments/assets/31c71f67-006a-4e96-8353-44a42f0c1863)

Rex's server runs on Linux, but there is no stable public Linux client yet.
The Windows client works well under Wine with a few fixes, and this flake
packages it with those fixes: a patched Wine, a bridge to the Linux server,
and a launcher. The app itself is unmodified; sessions, shells and your
`init.lua` stay with the Linux server.

> [!NOTE]
> *This is an unofficial project, not affiliated with or endorsed by
> Superlogical.*

## Quick start

You need x86_64 Linux with Nix flakes, Vulkan drivers (on distros other than
NixOS, [set them up for Nix](#other-distros) first), a Wayland compositor or
an X11 session, and a running Rex server, preferably a recent one: the app
works with older servers, but some of its features need a newer one (see
[Installing on Linux](https://www.superlogical.com/rex/docs/linux/installation)).

1. **Get access.** Rex for Windows is in a private beta, open to everyone in
   the [Rex Discord](https://www.superlogical.com/rex/docs/community/discord),
   so join that first.

2. **Add the app to your Nix store.** On Rex's
   [Installation](https://www.superlogical.com/rex/docs/installation) page,
   log in with Discord under *Windows* and copy the link of the *Download*
   button that appears (the client app, not the Windows server). Then run this
   and paste it:

   ```sh
   nix run github:b0o/rex-wine-flake#fetch-app
   ```

   It checks Superlogical's signature, and remembers where to get later
   builds, so you only need the link once
   ([details](#getting-the-app)).

3. **Run it.**

   ```sh
   nix run github:b0o/rex-wine-flake
   ```

   The first start takes about half a minute while Wine sets up its prefix.

To install it for good, use the [Home Manager module](#home-manager) or the
[package](#as-a-package-or-overlay).

## Contents

- [Getting the app](#getting-the-app)
- [Installing](#installing)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Reported working](#reported-working)
- [Limitations](#limitations)
- [Troubleshooting](#troubleshooting)
- [Updating](#updating)
- [Project status](#project-status)
- [Contributing](#contributing)
- [License](#license)

## Getting the app

The Rex for Windows download link is private, so this flake can't fetch it for
you; `fetch-app` adds the app to your Nix store instead. It asks for the link,
or for a file you've already downloaded, and doesn't keep the link. It checks
that the file is signed by Superlogical (Windows' Authenticode signature). If
it isn't, it warns you and asks before adding the file (use `--no-verify` to
skip).

The app also contains the address of its update feed, which is private too.
When you add the build this flake pins, `fetch-app` takes the address from it
and saves it to `~/.config/rex-wine/feed-url`, readable only by you (from any
other build, it doesn't). From then on, `fetch-app` without arguments
downloads the pinned build from the feed, so you don't need the link again.
`REX_WINE_FEED_URL` overrides the saved address.

### Which build you get

This flake pins one exact build of the app by its hash (see
[`sources.json`](pkgs/rex-wine-app/sources.json)), and rex-wine only uses
that file.

The download link from the Rex docs always gives you Superlogical's newest
build, which may be newer than the one this flake pins. `fetch-app` tells you
which case you're in:

- **It's the pinned build.** You're done.

- **It's a different build.** `fetch-app` says which build it is and whether
  it's newer or older than the pinned one, and offers to download the pinned
  build from the app's update feed instead (recommended), to keep the build
  you gave it, or to cancel. Without a terminal, pass `--pinned` or `--as-is`
  to choose.

  For an older build, it explains how to use the version of this flake that
  pinned it. To use a newer build before this flake pins it, give its hash to
  the Home Manager module:

  ```nix
  programs.rex-wine.app.hash = "sha256-…";   # the hash fetch-app printed
  ```

  Without Home Manager, override the package instead:

  ```nix
  rex-wine.override {
    rex-wine-app = rex-wine-app.override {hash = "sha256-…";};
  }
  ```

  A build other than the pinned one hasn't been tested with rex-wine, and
  there's no guarantee it works: some features may need a newer Rex server,
  or it may change something rex-wine relies on.

### After updating the flake

When you update the `rex-wine` input and it pins a newer build, building
rex-wine fails with *Rex for Windows build … isn't in the Nix store yet*.
Run the `nix run …#fetch-app` command the error prints; it's tied to the
revision you locked, so it adds the build that revision pins. It downloads
it from the saved feed; without one, it asks for a new link. If the feed no
longer has that build, download the app again from the
[Installation](https://www.superlogical.com/rex/docs/installation) page. If
you set `app.hash`, remove it once the flake pins your build or a newer one.

## Installing

`nix run` needs nothing else, and you don't need to allow unfree packages.
Wine's prefix is in `~/.local/share/rex-wine`.

### Home Manager

```nix
# flake.nix
inputs.rex-wine = {
  url = "github:b0o/rex-wine-flake";
  # Use your nixpkgs: Nix rebuilds the patched Wine libraries against
  # your Wine (about 90 seconds), and the binary cache doesn't help. Leave it
  # out to use the binary cache.
  inputs.nixpkgs.follows = "nixpkgs";
  # If you have a flake-parts input.
  inputs.flake-parts.follows = "flake-parts";
};
```

```nix
# Home Manager configuration
{ inputs, ... }: {
  imports = [ inputs.rex-wine.homeModules.default ];

  programs.rex-wine = {
    enable = true;
    defaultShell = "zsh";
  };
}
```

This installs the `rex-wine` command and a "Rex (Windows)" desktop entry.
The window's app ID is `rexapp.exe`. See [Options](#options) for the rest.

The module's package is built with this flake's nixpkgs, so your overlays
and nixpkgs config don't apply to it. To use yours, add the
[overlay](#as-a-package-or-overlay) and set
`package = pkgs.rexWinePackages.rex-wine`.

### As a package or overlay

`packages.x86_64-linux.rex-wine` takes the [options](#options) as `.override`
arguments. `overlays.default` adds `rex-wine`, `rex-wine-app`,
`rex-wine-fetch-app`, `wine-wayland-patched` and `rexWinePackages`. With the
overlay, your nixpkgs must allow the unfree `rexapp.exe`, `rex-wine-app` and
`rex-wine`.

### Other distros

On distros other than NixOS, programs from Nix don't find your GPU drivers by
default: they look in `/run/opengl-driver`, which only NixOS sets up. If
rex-wine finds no driver, it stops and tells you so. There are two fixes:

- **With Home Manager 25.11 or newer,** set this, switch, and run the `sudo`
  command it prints. It fixes other programs from Nix too. NVIDIA's own driver
  needs a few more settings; see
  [GPU on non-NixOS systems](https://home-manager.dev/manual/unstable/usage/gpu-non-nixos.html).

  ```nix
  targets.genericLinux.enable = true;
  ```

- **For AMD and Intel GPUs,** run rex-wine with its own copy of Mesa's
  drivers. It takes about 900 MB more disk space, and only uses them if it
  finds no others:

  ```sh
  nix run github:b0o/rex-wine-flake#with-mesa
  ```

  To install it, use the `rex-wine-with-mesa` package.

Drivers set up another way, such as with
[nixGL](https://github.com/nix-community/nixGL), work too.

### Binary cache (optional)

Building the two patched Wine libraries takes a minute or two. CI puts this
flake's patched Wine in a public Cachix cache; it holds only Wine, never Rex
for Windows. To download it instead of building it, add the cache to your
Nix settings (for example on NixOS):

```nix
nix.settings = {
  extra-substituters = [ "https://rex-wine.cachix.org" ];
  extra-trusted-public-keys = [
    "rex-wine.cachix.org-1:uO/GaLHixJlDUnqNWQIygR50e600qLf5guzI25Zqc0w="
  ];
};
```

or run `cachix use rex-wine`. It only helps with this flake's own nixpkgs, so
not with `inputs.nixpkgs.follows`.

## Configuration

### Options

Under `programs.rex-wine`:

| Option | Default | Description |
| --- | --- | --- |
| `defaultShell` | `"bash"` | Shell for new terminals, a program name on your `PATH`. Forces the app's `default_shell`; `null` leaves it to `config.ini`. |
| `defaultShellArgs` | `[]` | Arguments for `defaultShell`, e.g. `[ "-l" ]`. |
| `windowsCommands` | `[]` | Other programs `config.ini` uses as shells. The app only starts shells it can see, so these are linked into the prefix. |
| `driver` | `"auto"` | `"wayland"` (patched), `"x11"`, or `"auto"`: Wayland when `WAYLAND_DISPLAY` is set, otherwise X11. |
| `settings` | `{}` | App settings forced on every start, e.g. `{ "client.label" = "laptop"; }`. These override `config.ini` and the Settings page. Lists are passed as `[a, b]`. |
| `extraArgs` | `[]` | More arguments for the app. |
| `environment` | `{}` | Environment variables to set unless already set, e.g. `{ DXVK_HUD = "fps"; }`. |
| `initialConfig` | vsync off | Contents of `config.ini` if none exists yet. Written once. |
| `appDir` | `null` | Keep the app's folder outside the prefix, e.g. `"${config.xdg.configHome}/rex-wine"`. |
| `dataDir` | `null` | Absolute path for the Wine prefix, logs and state. Defaults to `$XDG_DATA_HOME/rex-wine`. |
| `palettes` | `{}` | Color palettes, as attribute sets of palette keys, ini text or paths. |
| `socket` | `null` | Rex server socket. Defaults to `$XDG_RUNTIME_DIR/rex/server.sock`. |
| `renderer` | `"dxvk"` | `"dxvk"` (Vulkan) or `"wined3d"` (OpenGL, much slower). |
| `hideMaximized` | `true` | Hide the maximized state from the app, so it fits its window rather than the whole monitor. |
| `scale` | `"auto"` | How much larger to draw the app, from 1 to 5, e.g. `1.5`. `"auto"` uses your Wayland monitor's scale. See [Display scaling](#display-scaling). |
| `bundledFonts` | `true` | Provide the app's default fonts (Cascadia Mono, and Inter Variable for Segoe UI). Without them, the app shows no text unless `config.ini` names installed fonts. |
| `wineDebug` | `"-all"` | Default `WINEDEBUG`. |
| `disabledWineDrivers` | Bluetooth, USB, HID | Wine drivers not to load. They copy devices into Wine's registry, which the app doesn't need; Bluetooth's made it grow until the app froze. `[]` loads them all. |
| `desktopEntry.enable`, `.name`, `.icon` | `true`, `"Rex (Windows)"`, `"rex-wine"` | The desktop entry. The icon is a theme name or a file; `"rex-wine"` is the app's own. |
| `ssh.disableMultiplexing` | `true` | With `programs.ssh.enable`, turn off `ControlMaster` for ssh started from Wine. Required for `ssh://` hosts. See [ssh](#ssh). |
| `app.hash`, `app.version` | `null` | Use a build other than the pinned one ([Which build you get](#which-build-you-get)). |

`package`, and the read-only `finalPackage` and `ssh.configFile`, are also
available.

The launcher always turns off the app's updater, hides the Windows shells
(cmd, PowerShell, WSL) and turns off the tray icon. The tray can be turned
back on with `settings."win32.show_tray_icon" = true`.

Everything else is set in the app's Settings page or in `config.ini`, under
`~/.local/share/rex-wine/prefix/drive_c/users/$USER/AppData/Local/Superlogical/Rex/`
(or `appDir`).

### Command line

| | |
| --- | --- |
| `rex-wine [args]` | Start the app; arguments are passed to it. |
| `rex-wine --stop` | Stop Wine in this prefix. |
| `rex-wine --wine <args>` | Run another program in the prefix. |

These environment variables override one start:

| Variable | Values |
| --- | --- |
| `REX_WINE_DRIVER` | `auto`, `wayland`, `x11` |
| `REX_WINE_SOCKET` | path to the server socket |
| `REX_WINE_RENDERER` | `dxvk`, `wined3d` |
| `REX_WINE_HIDE_MAXIMIZED` | `1` to hide the maximized state, `0` to show it |
| `REX_WINE_SCALE` | `auto`, or a number from 1 to 5 |

### ssh

The app's SSH tunnels to `ssh://` hosts exit at once when ssh shares
connections (`ControlMaster`). `ssh.disableMultiplexing` adds an `Include` of
`ssh.configFile`, a block that turns sharing off for ssh started from Wine, at
the top of `programs.ssh.includes`.

If you set `programs.ssh.includes` with `lib.mkForce`, that include is
dropped, and the module warns you. Add the file to your list yourself, before
any block that sets `ControlMaster`:

```nix
programs.ssh.includes = lib.mkForce [
  config.programs.rex-wine.ssh.configFile
  # …
];
```

Without Home Manager, the package's `sshConfig` attribute is the same file
(`rex-wine.sshConfig`); include it, or add this at the top of
`~/.ssh/config`:

```text
Match exec "test -n \"$WINEPREFIX\""
  ControlMaster no
  ControlPath none
```

### Display scaling

rex-wine draws Rex at your monitor's scale, by setting Wine's DPI to match
when Rex starts. If you had made up for a scaled monitor with a larger font or
`ui_scale_factor`, set those back.

- Wine has one DPI for all monitors. If yours have different scales, Rex uses
  the highest one, and looks too large on the others; set `scale` to choose
  another.
- After changing a monitor's scale, close every Rex window and start again.
- If you set the DPI yourself, such as with `rex-wine --wine winecfg`, `"auto"`
  keeps it.
- With the X11 driver, `"auto"` is 1.

### Performance

Under Wine the app can't redraw only what changed; it redraws whole frames
([§9.2][partial]). In testing, the settings that mattered were:

- **Vsync.** rex-wine seeds `config.ini` with `win32.vsync = false`: less
  CPU under load (19.5% instead of 23.9% of a core with every pane busy),
  and no hitches seen. With vsync on, a key showed up ~8 ms sooner when
  the app was otherwise idle, at the cost of more CPU and a few unexplained
  ~0.5 s outliers.

- **Cursor blink** is the app's only redraw while idle. To stop it, add
  this to `config.ini` (`[]` returns to the global section, so it works at
  the end of the file):

  ```ini
  []
  cursor_blink = false
  ```

The other effects (animations, smooth scrolling, the cursor trail,
transparency, blur and tiled rendering) didn't change CPU use or how soon a
key showed up, but the motion they add takes longer to settle, which may
make typing *feel* slower (that isn't measured). Set them to taste. Details
are in [§9.4][settings] and [bench/](bench/), which measures your own
setup. Reports from other machines are welcome, including how it feels:
open a [performance report][perf-report].

[settings]: docs/rex-windows-under-wine.md#94-settings-and-responsiveness-build-893
[partial]: docs/rex-windows-under-wine.md#92-tiled-partial-rendering-and-directcomposition
[perf-report]: https://github.com/b0o/rex-wine-flake/issues/new?template=performance.yml

### ntsync (optional)

Wine uses `/dev/ntsync` when it's readable. It made no measurable difference
to Rex in testing. On NixOS:

```nix
boot.kernelModules = [ "ntsync" ];
services.udev.extraRules = ''KERNEL=="ntsync", MODE="0644"'';
```

## How it works

| Part | Role |
| --- | --- |
| Patched Wine | Wine Staging from nixpkgs with fixes to the Wayland driver: monitor positions, rotated monitors, maximized windows, modifier keys and touchpad scrolling; and to DirectWrite: even letter spacing. Only the affected libraries are rebuilt. |
| DXVK | Direct3D 11 on Vulkan. |
| `rex-bridge.exe` | Serves the named pipe the app uses to find its server, and relays it to the Linux server's socket. |
| `normaliz.dll` | A proxy DLL that hides the maximized state from the app. |
| `ssh.exe` | Runs your Linux `ssh` for `ssh://` hosts. |
| Shell links | Make your shell visible to the app, which checks for it before starting a terminal. |
| `rex-wine` | Prepares the prefix, links the parts above, starts the bridge and the app, and stops Wine after the last window closes. |

[docs/rex-windows-under-wine.md](docs/rex-windows-under-wine.md) explains each
part in detail, along with measurements and testing notes.

## Reported working

| System | Desktop | GPU | Notes |
| --- | --- | --- | --- |
| NixOS | niri | NVIDIA | The maintainer's setup |
| Fedora 45 | KDE (Wayland), 200% scale | AMD, integrated | With [`#with-mesa`](#other-distros) |
| Omarchy | Hyprland, 150% scale | AMD, integrated (Radeon 880M) | With [`#with-mesa`](#other-distros) |

Does it work on yours? [Open an issue](https://github.com/b0o/rex-wine-flake/issues/new)
with your system, desktop and GPU, and anything you had to change.

## Limitations

- Developed and tested only with niri, an NVIDIA GPU and a US keyboard
  layout. Other setups rely on [reports](#reported-working); the
  X11 driver and AltGr layouts are untested, and scaled monitors only have
  automated tests.
- The app can't use partial rendering under Wine; it redraws full frames
  ([Performance](#performance)).
- `ssh://` hosts start the remote account's login shell.
- ssh's error messages appear in `rex-wine`'s output, not in the app.
  Authentication must work non-interactively (an agent or an unencrypted key),
  and `rex` must be on the remote `PATH`.
- Wine reads the monitor layout at startup. After changing monitors, close
  every Rex window.
- The app's action list differs from other Rex clients'. See
  [§11 of the write-up](docs/rex-windows-under-wine.md#11-key-bindings-when-several-clients-share-one-server)
  if several clients share one `init.lua`.

## Troubleshooting

`rex-wine` writes the app's and Wine's output to stderr. `bridge.log` and
`wineboot.log` are in `~/.local/share/rex-wine/`.

| Symptom | Fix |
| --- | --- |
| Build fails: *isn't in the Nix store yet* | Run the `fetch-app` command the error prints ([After updating the flake](#after-updating-the-flake)). |
| *no Rex server at …* | Start the Rex server, or set `socket`. |
| *the bridge didn't start* | Check `bridge.log`, run `rex-wine --stop`, then try again. |
| New tabs fail or try to run PowerShell | Make sure `defaultShell` is on your `PATH`. |
| *Vulkan found no GPU driver* | On distros other than NixOS, [set up your GPU drivers for Nix](#other-distros). |
| Black window or crash at start | Check Vulkan with `vulkaninfo`, or try `REX_WINE_RENDERER=wined3d`. |
| No text | Keep `bundledFonts` on, or set `font_family` and `ui_font_family` to installed fonts. |
| Bold text shows as boxes | Use a `.ttf` or variable font; Wine can't draw bold faces from `.ttc` collections. |
| Maximized window extends under a panel | Keep `hideMaximized` on. |
| Everything is too large or too small | Set [`scale`](#display-scaling). |
| Wrong monitor or size | Run `rex-wine --stop` and start again. |
| No window appears (seen on the first start after an update) | Run `rex-wine --stop` and start again. |
| `ssh://` host: *exit status 0* | Turn off ssh connection sharing ([ssh](#ssh)). |
| A setting won't change | It's forced by `settings` or `defaultShell`. |
| Start over | `rex-wine --stop && rm -rf ~/.local/share/rex-wine/prefix` (this removes the app's settings unless `appDir` is set). |

## Updating

Update the flake input and, if the pinned build changed, run the `fetch-app`
command the build error prints
([After updating the flake](#after-updating-the-flake)). Maintainers:
see [docs/updating.md](docs/updating.md) and [ROADMAP.md](ROADMAP.md).

## Project status

This flake exists only to bridge a gap, and parts of it only to cope with the
beta's privacy:

- **While Rex for Windows is in a private beta,** its download link, update
  feed and update key are private. That's why `fetch-app` exists, why the
  app is pinned by hash rather than downloaded, and why the repository and
  CI go out of their way never to reveal those addresses. Once the client is
  publicly available, that machinery can go and the app can be fetched
  normally.
- **Once Rex has a stable public Linux client,** this flake has no reason to
  exist, and the repository will be archived.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). It covers the checks to run, respecting
Superlogical's copyright, and keeping the beta's private details out of the
repository.

## License

This repository is licensed under the [MIT license](LICENSE).

The Wine patches in
[`pkgs/wine-wayland-patched/patches`](pkgs/wine-wayland-patched/patches) are
licensed under LGPL-2.1-or-later, like Wine itself.

Rex and Rex for Windows are proprietary software by Superlogical. They aren't
included in this repository, which refers to the app only by its hash. Your
use of Rex is subject to Superlogical's
[End User License Agreement](https://www.superlogical.com/terms) and
[Privacy Policy](https://www.superlogical.com/privacy).
