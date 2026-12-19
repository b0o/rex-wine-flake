# rex-wine

A Nix flake that runs Superlogical's [Rex](https://www.superlogical.com/rex)
for Windows client on Linux under Wine, connected to the Rex server running
on your machine.

The app is unmodified. Sessions, shells and your `init.lua` stay with the
Linux server; the Windows app only provides the interface.

> [!NOTE]
> This is an unofficial project, not affiliated with or supported by
> Superlogical. Rex for Windows is alpha software.

- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Limitations](#limitations)
- [Troubleshooting](#troubleshooting)
- [Updating](#updating)
- [License](#license)

## Requirements

- x86_64 Linux with Nix and flakes enabled.
- A Rex server on the same machine, at least the version in `server` in
  [`sources.json`](pkgs/rex-wine-app/sources.json). See
  [Installing on Linux](https://www.superlogical.com/rex/docs/linux/installation.md).
- Vulkan drivers, for DXVK.
- A Wayland compositor or an X11 session.
- Access to the Rex for Windows alpha (see below).

## Installation

### 1. Add the app to your Nix store

> [!WARNING]
> Rex for Windows is in a private alpha, available only to testers who enroll.
> To enroll, first join the [Rex Discord](https://www.superlogical.com/rex/docs/community/discord),
> then follow the enrollment instructions there (see
> [Installation](https://www.superlogical.com/rex/docs/installation)).

The Rex for Windows download link is private, so this flake can't fetch it for
you. Once you're enrolled in the alpha, copy the link to the Windows client app
(not the Windows server) from Rex's
[Installation](https://www.superlogical.com/rex/docs/installation) page, then
add it to your Nix store with the `fetch-app` script:

```sh
nix run github:b0o/rex-wine-flake#fetch-app
```

`fetch-app` asks for the link, or for a file you've already downloaded, and
doesn't keep the link. It checks that the file is signed by Superlogical
(Windows' Authenticode signature). If it isn't, it warns you and asks before
adding the file (use `--no-verify` to skip).

#### Which build you get

This flake pins one exact build of the app by its hash (see
[`sources.json`](pkgs/rex-wine-app/sources.json)), and rex-wine only uses
that file.

The download link from the Rex docs always gives you Superlogical's newest
build, which may be newer than the one this flake pins. `fetch-app` tells you
which case you're in:

- **It's the pinned build.** You're done.
- **It's a different build.** `fetch-app` still adds it to your Nix store and
  prints its hash, but rex-wine won't use it on its own. If the signature
  check passed, it's an official build, most likely a newer one. Either wait
  for this flake to pin that build, or use it now by giving its hash to the
  Home Manager module:

  ```nix
  programs.rex-wine.app.hash = "sha256-…";   # the hash fetch-app printed
  ```

  A build newer than the pinned one hasn't been tested with rex-wine, and
  there's no guarantee it works: it may need a newer Rex server, or change
  something rex-wine relies on.

#### After updating the flake

When you update the `rex-wine` input and it pins a newer build, building
rex-wine fails with *Rex for Windows build … isn't in the Nix store yet*.
Download the app again from the Installation page and run `fetch-app` again
to add the new build. If you set `app.hash`, remove it once the flake pins
your build or a newer one.

### 2. Run it

```sh
nix run github:b0o/rex-wine-flake
```

The first start takes about half a minute while Wine sets up its prefix in
`~/.local/share/rex-wine`. You don't need to allow unfree packages.

### With Home Manager

```nix
# flake.nix
inputs.rex-wine = {
  url = "github:b0o/rex-wine-flake";
  inputs.home-manager.follows = "home-manager";
};
```

```nix
# Home Manager configuration
{ inputs, ... }: {
  imports = [ inputs.rex-wine.homeManagerModules.default ];

  programs.rex-wine = {
    enable = true;
    defaultShell = "zsh";
  };
}
```

This installs the `rex-wine` command and a "Rex (Windows)" desktop entry. The
window's app ID is `rexapp.exe`.

You can also set `inputs.nixpkgs.follows = "nixpkgs"`. Nix then rebuilds the
two patched Wine libraries against your Wine (about 80 seconds), provided the
patches still apply to it.

### As a package or overlay

`packages.x86_64-linux.rex-wine` takes the options below as `.override`
arguments. `overlays.default` adds `rex-wine`, `rex-wine-app`,
`rex-wine-fetch-app`, `wine-wayland-patched` and `rexWinePackages`. With the
overlay, your nixpkgs must allow the unfree `rexapp.exe`, `rex-wine-app` and
`rex-wine`.

## Configuration

### Options

Under `programs.rex-wine`:

| Option | Default | Description |
| --- | --- | --- |
| `defaultShell` | `"bash"` | Shell for new terminals, by name on your `PATH`. Forces the app's `default_shell`; `null` leaves it to `config.ini`. |
| `windowsCommands` | `[]` | Other programs `config.ini` uses as shells. The app only starts shells it can see, so these are linked into the prefix. |
| `driver` | `"auto"` | `"wayland"` (patched), `"x11"`, or `"auto"`: Wayland when `WAYLAND_DISPLAY` is set, otherwise X11. |
| `settings` | `{}` | App settings forced on every start, e.g. `{ "client.label" = "laptop"; }`. These override `config.ini` and the Settings page. |
| `initialConfig` | vsync off | Contents of `config.ini` if none exists yet. Written once. |
| `appDir` | `null` | Keep the app's folder outside the prefix, e.g. `"${config.xdg.configHome}/rex-wine"`. |
| `palettes` | `{}` | Color palettes, as attribute sets of palette keys, ini text or paths. |
| `serverSocket` | `null` | Rex server socket. Defaults to `$XDG_RUNTIME_DIR/rex/server.sock`. |
| `renderer` | `"dxvk"` | `"dxvk"` (Vulkan) or `"wined3d"` (OpenGL, much slower). |
| `hideMaximized` | `true` | Hide the maximized state from the app, so it fits its window rather than the whole monitor. |
| `bundledFonts` | `true` | Provide the app's default fonts (Cascadia Mono, and Inter Variable for Segoe UI). Without them, the app shows no text unless `config.ini` names installed fonts. |
| `wineDebug` | `"-all"` | Default `WINEDEBUG`. |
| `ssh.disableMultiplexing` | `true` | With `programs.ssh.enable`, turn off `ControlMaster` for ssh started from Wine. Required for `ssh://` hosts. |
| `app.hash`, `app.version` | `null` | Use a build other than the pinned one. |

`package` and the read-only `finalPackage` are also available.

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
| `REX_WINE_WINED3D` | `1` for WineD3D, `0` for DXVK |
| `REX_WINE_SHOW_MAXIMIZED` | `1` to show the maximized state, `0` to hide it |

### ssh without Home Manager

If you maintain `~/.ssh/config` yourself and use `ControlMaster`, add this at
the top so `ssh://` hosts work:

```
Match exec "test -n \"$WINEPREFIX\""
  ControlMaster no
  ControlPath none
```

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
| Patched Wine | Wine Staging from nixpkgs with fixes to the Wayland driver: monitor positions, rotated monitors, maximized windows and modifier keys. Only the two affected libraries are rebuilt. |
| DXVK | Direct3D 11 on Vulkan. |
| `rex-bridge.exe` | Serves the named pipe the app uses to find its server, and relays it to the Linux server's socket. |
| `normaliz.dll` | A proxy DLL that hides the maximized state from the app. |
| `ssh.exe` | Runs your Linux `ssh` for `ssh://` hosts. |
| Shell links | Make your shell visible to the app, which checks for it before starting a terminal. |
| `rex-wine` | Prepares the prefix, links the parts above, starts the bridge and the app, and stops Wine after the last window closes. |

[docs/rex-windows-under-wine.md](docs/rex-windows-under-wine.md) explains each
part in detail, along with measurements and testing notes.

## Limitations

- Tested only with niri, an NVIDIA GPU and a US keyboard layout. Other
  compositors, GPUs, fractional scaling, the X11 driver and AltGr layouts are
  untested.
- The app can't use partial rendering under Wine; it redraws full frames.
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
| Build fails: *isn't in the Nix store yet* | Run `fetch-app`. |
| *no Rex server at …* | Start the Rex server, or set `serverSocket`. |
| *the bridge didn't start* | Check `bridge.log`, run `rex-wine --stop`, then try again. |
| New tabs fail or try to run PowerShell | Make sure `defaultShell` is on your `PATH`. |
| Black window or crash at start | Check Vulkan with `vulkaninfo`, or try `REX_WINE_WINED3D=1`. |
| No text | Keep `bundledFonts` on, or set `font_family` and `ui_font_family` to installed fonts. |
| Bold text shows as boxes | Use a `.ttf` or variable font; Wine can't draw bold faces from `.ttc` collections. |
| Maximized window extends under a panel | Keep `hideMaximized` on. |
| Wrong monitor or size | Run `rex-wine --stop` and start again. |
| `ssh://` host: *exit status 0* | Turn off ssh connection sharing (`ssh.disableMultiplexing`). |
| A setting won't change | It's forced by `settings` or `defaultShell`. |
| Start over | `rex-wine --stop && rm -rf ~/.local/share/rex-wine/prefix` (this removes the app's settings unless `appDir` is set). |

## Updating

Update the flake input and, if the pinned build changed, run `fetch-app`
again. Maintainers: see [docs/updating.md](docs/updating.md) and
[ROADMAP.md](ROADMAP.md).

## License

- This repository: [MIT](LICENSE).
- The Wine patches in
  [`pkgs/wine-wayland-patched/patches`](pkgs/wine-wayland-patched/patches):
  LGPL-2.1-or-later, like Wine.
- Rex for Windows is proprietary software by Superlogical. It isn't included
  here; this flake refers to it only by hash.
