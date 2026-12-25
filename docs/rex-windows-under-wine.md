# Running Rex for Windows on Linux under Wine

This is a write-up of what we learned getting Superlogical's **Rex for Windows**
client to run well on Linux under Wine, backed by a native Linux Rex server.
It's the background for this flake: it explains why each part exists, how the
pieces behave and what goes wrong. The [README](../README.md) covers using the
flake; [§17](#17-how-this-flake-implements-it) maps this write-up to its code.

Where something depended on the machine it was developed on, that is called
out, and "tested on" sections say what was actually verified. Anything not
tested is marked as such.

Contents:

1. [The shape of the solution](#1-the-shape-of-the-solution)
2. [Tested environment and versions](#2-tested-environment-and-versions)
3. [Getting and pinning the app](#3-getting-and-pinning-the-app)
4. [Connecting the app to a Linux Rex server](#4-connecting-the-app-to-a-linux-rex-server)
5. [Shells and sessions](#5-shells-and-sessions)
6. [The app's configuration](#6-the-apps-configuration)
7. [Display: X11 vs Wayland, monitors and maximizing](#7-display-x11-vs-wayland-monitors-and-maximizing)
8. [Keyboard input under Wine's Wayland driver](#8-keyboard-input-under-wines-wayland-driver)
9. [Rendering and performance](#9-rendering-and-performance)
10. [Fonts](#10-fonts)
11. [Key bindings when several clients share one server](#11-key-bindings-when-several-clients-share-one-server)
12. [Remote hosts over SSH](#12-remote-hosts-over-ssh)
13. [Patching Wine without rebuilding all of it](#13-patching-wine-without-rebuilding-all-of-it)
14. [Wine prefix and process lifecycle](#14-wine-prefix-and-process-lifecycle)
15. [Testing techniques that worked](#15-testing-techniques-that-worked)
16. [Known limitations and open questions](#16-known-limitations-and-open-questions)
17. [How this flake implements it](#17-how-this-flake-implements-it)
18. [References](#18-references)

---

## 1. The shape of the solution

Rex is a terminal multiplexer with a server (`rex`, Go, runs natively on
Linux) and GUI clients. There is no official Linux GUI client. Rex for Windows
(`rexapp.exe`, a single executable) normally talks to a Rex server it bundles.
Under Wine we instead point it at the **native Linux Rex server** that is
already running for the user, so sessions, shells and configuration all live on
the Linux side and the Windows app is "just" the GUI.

The working setup has these parts:

| Part | Kind | Why it exists |
| --- | --- | --- |
| `rexapp.exe` | Superlogical's signed binary | The client itself, unmodified. |
| Wine (Staging, WoW64) | nixpkgs, three libraries patched | Runs the app. Patched for multi-monitor and keyboard bugs in the Wayland driver ([§7](#7-display-x11-vs-wayland-monitors-and-maximizing), [§8](#8-keyboard-input-under-wines-wayland-driver)), and for uneven letter spacing in DirectWrite. |
| DXVK | nixpkgs | Direct3D 11 on Vulkan; much faster than Wine's own D3D ([§9](#9-rendering-and-performance)). |
| `rex-bridge.exe` | small mingw C program | Serves the named pipe the app looks for its local server on and relays it to the Linux server's Unix socket ([§4](#4-connecting-the-app-to-a-linux-rex-server)). |
| `normaliz.dll` proxy | small mingw C DLL | Hides the "maximized" state from the app so compositor-maximized windows lay out correctly ([§7.4](#74-maximized-windows-the-work-area-problem-and-the-normalizdll-proxy)). |
| `unix-exec.exe` + `unix-exec-helper` | mingw C + native C | Stand in for Windows' `ssh.exe`, running the Linux `ssh` so remote `ssh://` hosts work ([§12](#12-remote-hosts-over-ssh)). |
| Shell links | symlinks in the prefix | Make Linux shells (e.g. `nu`) visible to the app as `C:\windows\system32\<name>.exe` ([§5](#5-shells-and-sessions)). |
| Launcher script | shell | Keeps the prefix in step with Wine/DXVK, installs the pieces above, starts the bridge then the app, and cleans up when the last window closes ([§14](#14-wine-prefix-and-process-lifecycle)). |

Nothing in the app binary is modified; every fix is either in Wine, in a DLL the
app loads, in a helper program, or in configuration.

## 2. Tested environment and versions

| Component | Version |
| --- | --- |
| Rex for Windows | 0.1.1 preview builds 776 (`0.1.1-preview.56`), 822 (`0.1.1-preview.58`) and 879 |
| Rex server (Linux) | `1.0.2-snapshot.3201` (API revision 41) |
| Wine | nixpkgs `wineWow64Packages.staging`, **11.23** (development series) |
| DXVK | nixpkgs, 3.1.1 |
| Kernel | xanmod, with the `ntsync` module available |
| Compositor | niri (Wayland), with xwayland-satellite for X11 apps |
| GPU | NVIDIA RTX 4080, proprietary driver |
| Monitors | three: one rotated portrait 1440×2560 (transform 270), two 3840×2160, side by side |

- **Wine version matters.** Nixpkgs' *stable* Wine 11.0 predates fixes the app
  relies on; everything here used the 11.x development series via Staging.
- **Server version.** Each app build is made from a particular Rex release,
  whose Windows server it bundles (the update feed's item description names
  it; see [§3](#3-getting-and-pinning-the-app)). That isn't a minimum: the app
  checks the server's API revision and works with older servers, but turns
  off features they lack ("A newer version of the Rex server is required to
  use this feature"). A recent Linux server gets the most out of it.
- Only `x86_64-linux` was tested.

## 3. Getting and pinning the app

- **Availability.** Rex for Windows is in beta and available to everyone in
  the [Rex Discord](https://www.superlogical.com/rex/docs/community/discord),
  who log in with Discord on Rex's
  [Installation](https://www.superlogical.com/rex/docs/installation) page to
  download the newest build. The download is private, so this flake never
  contains it or its address: the user adds the file to their Nix store
  (`rex-wine-fetch-app`), and the package only pins its hash
  ([README](../README.md#getting-the-app)).
- **The download is the app.** It's `rexapp.exe` itself, not an installer; it
  runs directly. (It does have its own `--install` / `--uninstall` flags,
  which aren't needed.)
- **Update feed.** The app's own updater reads an XML feed that lists recent
  builds (15 at the time of writing), each with its build number, version,
  download, size and Ed25519 signature. The feed is private too; the
  maintainers' update script reads its address from the environment.
  The app contains the feed's address. Other text in the app could look
  like it, so the update script records `feedTag` in `sources.json`: an HMAC
  of the address, keyed with a SHA-256 of a fixed prefix and the whole file.
  That isn't the file's published hash, so only someone with the file can
  test a guessed address against the tag. `rex-wine-fetch-app` uses it to
  pick the address out of the pinned build and saves it in the user's config
  directory, so later the exact pinned build can be fetched from the feed
  and checked against its hash. Every address either script requests, and
  every redirect, must be `https` on `superlogical.com`.
- **Verify signatures like the app does.** Each download is signed with
  Ed25519, with a key built into the app (it isn't published, so it's kept
  out of the repo as well). Verify with OpenSSL by wrapping the raw 32-byte
  key in an SPKI DER header (`30 2a 30 05 06 03 2b 65 70 03 21 00` + key) and
  running
  `openssl pkeyutl -verify -pubin -keyform DER -rawin -in rexapp.exe -sigfile sig`.
  Also check the size matches the feed. Pin the SRI hash and signature.
- **Authenticode.** The executable is also signed for Windows, by
  "Superlogical, Inc." through Microsoft's code-signing service, with short-lived
  certificates and a trusted timestamp. Unlike the feed signature, anyone can
  check this one. `rex-wine-fetch-app` verifies it offline with
  [signify](https://github.com/ralphje/signify), against Microsoft's
  trusted-root list (the one Windows uses), and requires that signer, since
  any certificate from those roots would otherwise pass. It doesn't check
  revocation lists. Wine itself never checks signatures.
- **Bundled server version.** The feed item's description names the Rex
  release the build came from ("Rex 1.0.2-preview.3"): the version of the
  Windows server inside the app, which rex-wine never runs. It's recorded as
  `server`, for reference only; it isn't the oldest server the app accepts.
- **Turn off the app's own updater** (`updates.check_automatically`,
  `updates.download_automatically`, `updates.install_automatically` = false):
  the package manager owns the version, and a self-updating binary inside a
  read-only store is pointless anyway.
- **Cadence.** Preview builds come out very often (776 → 822 in a couple of
  days). An update script plus a pinned `sources.json` is a good fit. The
  [Windows changelog](https://www.superlogical.com/rex/changelog?platform=windows)
  says what changed.
- **Check after updating** that the build still imports what the
  `normaliz.dll` proxy relies on (`objdump -p rexapp.exe`: `Normaliz.dll` with
  `IdnToAscii`/`IdnToUnicode`, and user32's `IsZoomed`, `GetWindowPlacement`,
  `GetWindowLongW`, `GetWindowLongPtrW`, `RegisterClassExW`). Builds 776, 822
  and 879 were identical in this respect.
- **App icon.** Extract it from the executable with icoutils:
  `wrestool -x -t 14 -n APPICON rexapp.exe > rex.ico; icotool -x rex.ico`.

## 4. Connecting the app to a Linux Rex server

### 4.1 How the app finds its local server

The app connects to its local server over a **named pipe**:
`\\.\pipe\rex-<user SID>` (e.g. `rex-S-1-5-21-…-1000`). Normally its bundled
server creates that pipe. Under Wine there is no Windows server running (and we
don't want one), so a small Windows program, `rex-bridge.exe`, creates the pipe
and relays each connection to the Linux server's Unix socket
(`$XDG_RUNTIME_DIR/rex/server.sock` by default).

Useful facts:

- **Wine's Winsock supports `AF_UNIX`** and `connect()` to a *Linux* socket path
  works directly from a Windows program. No Linux helper is needed for the
  bridge. (Use a `sockaddr` with a 108-byte `sun_path`; the path is the Linux
  path in UTF-8.)
- **Pipe ownership gotcha.** The app *refuses a pipe owned by another account*.
  Wine creates new objects owned by **Administrators**, so a naïvely created
  pipe is rejected. The bridge must create the pipe with an explicit security
  descriptor that makes the user's SID the owner and only grants that SID:
  `O:<sid>D:P(A;;GA;;;<sid>)`. Also use `PIPE_REJECT_REMOTE_CLIENTS`.
- **The protocol is just a byte stream** relayed both ways; the bridge doesn't
  need to understand it. When the server hangs up, cancel the pending pipe read
  (`CancelIoEx`) so the app actually notices the disconnect.
- **One bridge per prefix.** A named mutex (`Local\rex-bridge`) makes a second
  bridge exit immediately (after signalling "ready"), so several app windows in
  the same prefix share one bridge.
- **Start order.** Start the bridge, wait for it to signal that the pipe exists
  (we used a "ready" file it creates), then start the app. Otherwise the app may
  try its bundled server first.
- **The app also extracts its bundled server** into its folder
  (`…\Superlogical\Rex\bin\rex.exe`, plus `OpenConsole.exe`). It never needs to
  run with the bridge in place, but the Windows `rex.exe` is handy for testing
  under Wine ([§15](#15-testing-techniques-that-worked)).
- **Environment leakage.** If the launcher is started from inside a Rex
  terminal, `REX_SERVER`, `REX_SESSION`, `REX_BLOCK`, `REX_CLIENT` and
  `REX_RUNTIME_DIR` point at *that* terminal's context. Unset them before
  starting Wine.

### 4.2 What the Linux server sees

- The app shows up in `rex client ls` as kind `app`, with its name and
  version (e.g. `0.1.1-preview.58`), the label from its `[client] label`
  setting, and principal `uid … over unix` (because the bridge connects over
  the Unix socket).
- With `[client] remote_control = true` the server and CLI can drive it
  (`rex -C <label|id> actions`, `rex -C … keymap`, `rex -C … do <action>`),
  which is very useful for testing.
- The app runs actions from **its own local server's** configuration file
  (here: the Linux server's `init.lua`). See
  [Where Lua Runs](https://www.superlogical.com/rex/docs/reference/lua).

## 5. Shells and sessions

- **The app validates shells on the Windows side.** Before creating a session or
  window, it checks that the configured shell's program exists *as a Windows
  executable*. If it doesn't, it silently falls back to `powershell.exe`, which
  the Linux server of course can't run. The server then runs the program **by
  name on Linux**.
  - Fix: make each Linux shell visible as `C:\windows\system32\<name>.exe`, e.g.
    a symlink `system32/nu.exe → /path/to/nu`. The app only checks that the file
    exists; it's never executed by Wine.
  - Then set `default_shell = nu` and a `[shells.nu]` entry in `config.ini`.
- **Hide the Windows shells.** The defaults (`cmd`, `powershell`, `wsl` and their
  admin variants) can't work against a Linux server; disable them with
  `shells.<id>.disabled = true`.
- **Remote hosts get the remote login shell.** A Rex server starts the account's
  **login shell** for a new terminal and **ignores `$SHELL`** (verified with a
  throwaway server started with `SHELL=nu`: it still started bash). Rex for
  Windows' shell setting applies only to local terminals, and its remote host
  entries have no shell field (Superlogical's
  [Mac settings](https://www.superlogical.com/rex/docs/reference/mac-settings)
  say the same: the startup command is for new *local* terminals). Other
  clients (e.g. the community rex-rune client) can send a per-host shell, so
  the difference is client-side. An SSH config can't change this either: the
  app's SSH connection is a `-N` port forward, and terminals are started by the
  remote Rex server, not by SSH.
  - A workable remote-side fix, if the remote login shell is bash: at the top of
    the interactive bashrc, `exec` the preferred shell only when *all* of these
    hold: interactive (`$-` contains `i`), `TERM_PROGRAM=rex`, not running a
    `-c` string (`BASH_EXECUTION_STRING` unset), and the **parent process is the
    Rex server** (`/proc/$PPID/comm` is `rex`). Then typing `bash` inside the
    terminal, `bash -c …`, and commands over ssh all stay bash. Rex terminals
    also set `REX_BLOCK`, `REX_BIN_DIR` and `TERM_PROGRAM_VERSION`.

## 6. The app's configuration

- **Location:** `%LOCALAPPDATA%\Superlogical\Rex\` →
  `<prefix>/drive_c/users/<user>/AppData/Local/Superlogical/Rex/`. It contains
  `config.ini` (user settings, rewritten by the app's Settings page),
  `default_config.ini` (every setting with comments; the best reference),
  `palettes/`, `fonts/`, `data/` and `bin/` (the bundled server).
- **Live reload.** The app watches `config.ini` and applies changes immediately;
  no restart needed for most settings.
- **Command-line overrides.** `rexapp.exe --config:<section>.<key>=<value>`
  (e.g. `--config:win32.vsync=false`, `--config:dev.use_tiled_rendering=false`)
  overrides `config.ini` for that run. Good for forcing a few values from a
  package, and for A/B testing. Values forced this way win over the Settings
  page, which can confuse users; keep them to things that *must* be forced
  (updater off, Windows shells off).
- **Keeping config outside the prefix.** Prefixes get recreated (new Wine,
  corruption, experiments). Symlinking the whole `Superlogical\Rex` folder to a
  directory outside the prefix keeps settings across prefixes and lets users put
  `config.ini` under version control (ignore everything else in that folder; it
  includes a 50 MB `rex.exe`). If a real folder is already there, move it aside
  rather than deleting it.
- **Unknown settings warn at startup**, e.g. `[config] line 307: unknown setting
  "keybinds.server_action_run"` after that key was removed between builds. Keep
  user configs minimal and diff against `default_config.ini` after updates.
- **Key binding syntax** (`[keybinds]`): `action = keys[, more keys]`, sequences
  with `>`, modes with `mode/action`, and `action =` (empty) to remove a
  default. **`super` means Ctrl on Windows** (Cmd on macOS); `meta` is the Win
  key.
- **Palettes** are small ini files in `palettes/`: `name`, `background`,
  `foreground`, `cursor`, `cursor_text`, `terminal_selection_background`,
  `terminal_selection_foreground`, and `colors = [16 × #rrggbb]`. They can be
  generated from another terminal's theme and symlinked in.
- **Tray.** `win32.show_tray_icon` / `minimize_to_tray_on_quit`: under a
  compositor without a system tray (or without XEmbed tray support) these are
  better off.
- `win32.window_backdrop = mica` and similar Windows-11 effects are accepted;
  their visual result under Wine wasn't evaluated.

## 7. Display: X11 vs Wayland, monitors and maximizing

### 7.1 Choosing the driver

- Wine picks its **Wayland driver** (`winewayland.drv`) when `DISPLAY` is unset
  and `WAYLAND_DISPLAY` is set; otherwise X11 (via Xwayland). The launcher
  selects by unsetting `DISPLAY`.
- **A running wineserver keeps the driver it started with.** Switching drivers
  requires stopping Wine (`wineserver -k; wineserver -w`) first.
- Performance was the same on both (≈7.5% idle CPU, [§9](#9-rendering-and-performance)).
- We chose **native Wayland**: no Xwayland/xwayland-satellite scaling blur, the
  compositor sees a real Wayland window, and app windows behave like other
  windows. The cost was three Wine bugs (below) and the keyboard bugs in
  [§8](#8-keyboard-input-under-wines-wayland-driver), all fixed with patches.
- X11 would likely avoid all of those bugs (XRandR gives correct positions and
  rotation; XKB modifiers come with key events), but this was **not tested**
  beyond CPU usage. Scaling under it was not evaluated.
- **Scaled monitors.** Wine 11.23's Wayland driver keeps windows sharp on
  a scaled monitor but doesn't enlarge them: at 200% the app draws at half
  size. Setting Wine's DPI (`LogPixels` in `HKCU\Control Panel\Desktop`) to
  96 times the scale fixes that, and the app follows it, also at 150%. The
  launcher sets it from the compositor's outputs (pixels divided by the size
  in the layout, as `wl_output` only has whole scales). Wine gives every
  monitor the same DPI; upstream has a
  [draft](https://gitlab.winehq.org/wine/wine/-/merge_requests/11341) for one
  per monitor, which would replace this.

### 7.2 Multi-monitor bugs in Wine's Wayland driver (Wine 11.23)

All three are fixed by a patch to `win32u` and `winewayland.drv`:

1. **Every monitor at 0,0.** win32u took a monitor's position from its *mode
   list*. Host mode lists don't carry positions; only the *current* mode does.
   Compositors that advertise a single mode per output (niri does) therefore got
   every monitor placed at 0,0. Fix: when there is one mode, use the current
   mode's position.
2. **Rotated outputs overlap their neighbours.** The Wayland driver ignored the
   output's transform, so a portrait monitor reported landscape dimensions.
   Fix: remember the `wl_output` transform and report modes as Win32 sees them.
3. **Maximized/fullscreen content drawn offset.** Wayland never tells a client
   where its window is, so Wine keeps the Win32 position the window was created
   at. Apps place a maximized window's client area at the monitor's work area,
   so a maximized window whose Win32 position isn't at a monitor's corner draws
   offset from its surface. Fix: when the compositor maximizes/fullscreens a
   window, find the monitor the configured size fits (preferring the current
   one) and move the Win32 window to its top-left.

**Wine reads the monitor layout at startup.** A long-lived wineserver keeps the
old layout after monitors change, so the launcher shuts Wine down when the last
app window closes (see [§14](#14-wine-prefix-and-process-lifecycle)); the next
start sees the current monitors.

### 7.3 Window identity

- Wine names a window's class/app_id after the executable, so install it under a
  **stable file name** (`rexapp.exe`) and use `StartupWMClass=rexapp.exe` in the
  desktop entry. Compositor rules can match `app_id == "rexapp.exe"`.

### 7.4 Maximized windows: the work-area problem and the `normaliz.dll` proxy

- **Symptom.** A compositor "maximize" (in niri: *maximize-to-edges*, which
  fills the output without gaps but leaves room for a bar) made the bottom of
  Rex disappear under the bar.
- **Cause.** Wine passes a Wayland maximize through as a Win32 *maximized*
  window. Rex draws its own frame and, like many such apps, lays itself out in
  the **monitor's work area** when maximized, not in its window. Wayland has no
  concept of a work area (panels and exclusive zones are invisible to clients),
  so Wine reports the whole monitor, and Rex lays out for an area larger than
  its window.
- **Fix.** Make Rex not know it's maximized; then it simply fills its window,
  exactly as it does when tiled. Since we can't change the app, we inject code
  through a DLL it loads:
  - Rex imports `Normaliz.dll` for just two functions (`IdnToAscii`,
    `IdnToUnicode`). A proxy `normaliz.dll` forwards those two to Wine's
    implementation and, on load, patches the app's **import address table** so
    `IsZoomed`, `GetWindowPlacement`, `GetWindowLongW`/`GetWindowLongPtrW`
    (`GWL_STYLE`, clearing `WS_MAXIMIZE`) report "not maximized". It also wraps
    the window procedures of classes Rex registers (`RegisterClassExW`) so
    `WM_SIZE` with `SIZE_MAXIMIZED` arrives as `SIZE_RESTORED`.
  - **DLL search gotcha.** Wine searches `system32` *before* the application's
    folder, and `system32` contains a placeholder for Wine's builtin
    `normaliz.dll`. So the proxy must be placed **in `system32`** (replacing the
    placeholder, like DXVK's DLLs) with `WINEDLLOVERRIDES=normaliz=n`. `wineboot
    -u` restores the placeholder when Wine changes, so the launcher re-links it
    on every start.
  - A toggle to disable the proxy (`normaliz=b`) is useful for debugging.
- **Tested:** maximize-to-edges on each of the three monitors gave the correct
  size (1440×2520 on the portrait one, 3840×2118 on the 4K ones with the bar
  kept), and the content filled the window.
- This is a general technique: a tiny proxy for a rarely used DLL the app
  imports is a cheap, rebuild-in-seconds way to adjust how the app sees Win32,
  without touching the signed binary.

## 8. Keyboard input under Wine's Wayland driver

### 8.1 Modifiers that arrive without key events

- **Symptom.** Tools that type shortcuts through a Wayland *virtual keyboard*
  (`wtype`, as used by dictation and paste tools) sent Ctrl+Shift+V, and Rex
  typed a capital `V`. Pressing the keys physically worked. Native Wayland apps
  handled the virtual keyboard fine.
- **Cause.** `wtype -M ctrl -M shift -k v` doesn't press Ctrl and Shift as keys;
  it only *reports them held* through `wl_keyboard.modifiers`. Wine's Wayland
  driver updates its XKB state from that event (so the `v` is shifted) but never
  updates Win32's key state. Its own source says so:
  `/* FIXME: Sync wine modifier state with XKB modifier state. */`. Upstream
  master had the same FIXME at the time.
- **Fix (Wine patch to `wayland_keyboard.c`).** In the modifiers handler, for
  Shift, Ctrl and Alt: if XKB reports the modifier held but Win32 has it up,
  inject a press of the left-hand key; release it when XKB no longer reports it.
  Only release keys injected this way, so physical keys (and the extra Right
  Ctrl Wine synthesizes for AltGr) are left alone.
- **Second gotcha: send by virtual key, not scancode.** The first version
  injected by scancode and did nothing. `wtype` uploads **its own keymap** to the
  compositor, so the usual modifier scancodes may be mapped to unrelated
  keysyms. Injecting with `wVk = VK_LCONTROL` etc. works regardless of keymap.
- A side benefit: modifiers already held when a Wine window gets focus should
  now register too (untested).
- An application-level workaround is possible without patching Wine: have the
  tool send real modifier key presses (`wtype -P Control_L -P Shift_L … -p …`)
  when a Wine window is focused. It works but must be done per tool.

### 8.2 Ctrl+Alt+key typed a plain character (AltGr)

- **Symptom.** Ctrl+Alt+J / Ctrl+Alt+K typed `j`/`k` instead of reaching the
  app (and programs in the terminal) as shortcuts.
- **Cause.** Windows treats Ctrl+Alt as AltGr. Wine's Wayland driver gave
  *every* key an AltGr character, even where AltGr changes nothing (all of a US
  layout), so Ctrl+Alt+key produced the key's plain character and apps took it
  as text.
- **Fix (same patch).** Only give a key an AltGr character if AltGr actually
  changes what it types, as Windows layouts do.

### 8.3 Using `wtype` for testing

- `wtype` numbers its keymap from evdev code 1 in order of first use, so
  `wtype -k v` sends evdev code 1 (Escape on a normal layout). Compositors or
  apps that read keys by position see the wrong key. Releasing placeholder
  keysyms first (e.g. `-p U2460 -p U2461 …`, N−1 of them) puts the next key on
  evdev code N; Ctrl, Shift and V are 29, 42 and 47.

## 9. Rendering and performance

### 9.1 Direct3D: DXVK vs WineD3D

- Use **DXVK** for `d3d11` and `dxgi` (symlink its DLLs into `system32` and set
  `WINEDLLOVERRIDES=d3d11,dxgi=n`). Wine's own WineD3D (OpenGL-based) works but
  costs an order of magnitude more CPU (table below).
- **GPU shows as AMD.** With an NVIDIA GPU, the app logs
  `GPU: NVIDIA GeForce RTX 4080 (vendor 1002, device 73df …)`: DXVK reports an
  AMD vendor ID for NVIDIA by default (`dxgi.hideNvidiaGpu`, see
  [dxvk.conf](https://github.com/doitsujin/dxvk/blob/master/dxvk.conf)). It's
  harmless here.
- Set `DXVK_LOG_LEVEL=none` in normal use to avoid log files.

### 9.2 Tiled (partial) rendering and DirectComposition

Rex for Windows has **tiled rendering**: redraw only changed tiles and present
partial frames. It reports which mode it got in its log as `[render] present:
legacy` or `[render] present: composition (partial)`.

- **Partial presents need a DirectComposition swap chain**
  (`CreateSwapChainForComposition`). Under DXVK it falls back to `legacy`
  (full-frame) presenting, so tiled rendering effectively does nothing.
- **DXVK's `dxgi.enableDummyCompositionSwapchain = True`** (via `DXVK_CONFIG`)
  makes the app choose `composition (partial)`, but Wine's DirectComposition is
  mostly stubs (`fixme:dcomp:visual_SetContent … semi-stub`,
  `device_Commit … semi-stub`) and nothing ever reaches the window: the result
  is a **black window**. Early runs that seemed to work were flukes; clean
  isolated runs were consistently black.
- **Wine Staging's `dcomp-DCompositionCreateDevice2` patch set** implements
  enough of DirectComposition to work **with WineD3D**: a background thread
  copies the swap chain's front buffer into the window through Direct2D/GDI.
  With WineD3D for `d3d11`/`dxgi` (`renderer = "wined3d"`), Rex
  really does present partial frames: its self-check reported *747 partial,
  14 full, 0 partial frames that differed from a full redraw*. But it costs
  ~90% of a core (below), because of the CPU copy plus WineD3D. It doesn't work
  with DXVK, because the copy reads a buffer DXVK's stand-in swap chain never
  fills.
- **Conclusion:** use DXVK with legacy presenting. Tiled rendering can be left
  on (it's harmless and would start working if Wine/DXVK gain real composition
  support) or turned off; it made no measurable difference.

### 9.3 Measurements

Rex process CPU (% of one core), averaged over 15 s, fresh prefix, one app
instance, a fresh empty session, redraw overlay and self-checks off:

| Setup | Idle | Busy (10 lines/s) | Heavy (~200 lines/s) |
| --- | --- | --- | --- |
| DXVK, legacy present, vsync on | 7.5–7.9% | 14.0–14.1% | 34.9% |
| **DXVK, legacy present, vsync off** | **6.1–6.3%** | **9.8–10.3%** | **30.3–32.1%** |
| WineD3D + Staging DirectComposition (partial frames) | 89% | 96–99% | – |
| DXVK + dummy composition swap chain | black window | – | – |

Settings that made **no meaningful difference** (within run-to-run noise of
1–2 points): cursor blink, animations, X11 vs Wayland driver, ClearType on/off,
tiled rendering on/off, `ntsync`, DXVK `dxgi.maxFrameLatency = 1`.
DXVK `dxvk.latencySleep = False` was slightly *worse* (8.5% idle).

- **Turn the app's vsync off** (`win32.vsync = false`). With vsync on, DXVK's
  frame-pacing thread (`dxvk-frame`) woke ~146,000 times in ~25 s of idling.
  On Wayland the compositor composites every frame, so app-side vsync doesn't
  prevent tearing, and Rex only draws when something changes.
- **Ligatures cost a little under load.** With `font_ligatures = true`, CPU
  rose ~1 point for ordinary streaming output and ~9% relative (37.8–38.7% →
  41.5–42.0%) for heavy output full of ligature sequences (`->`, `!=`, `=>`,
  `===`). Nothing at idle.
- **`ntsync`** ([kernel docs](https://docs.kernel.org/userspace-api/ntsync.html))
  works with Wine 11 automatically when `/dev/ntsync` exists and is readable
  (load the module and add a udev rule like `KERNEL=="ntsync", MODE="0644"`;
  Wine opens it read-only). Wine had ~1,000 ntsync handles open, but Rex's own
  CPU didn't change. Its savings would be in `wineserver`, which wasn't
  measured. Harmless to enable.
- **What remains** (~6% idle) is Rex's own main loop on a timer; not tunable from
  outside.
- **Methodology gotchas** (things that invalidated earlier measurements):
  - The app's developer redraw overlay (`dev.show_tiled_redraw_regions`) and
    self-check (`dev.verify_tiled_rendering`) cost CPU themselves.
  - **The app's CPU depends on what it displays.** A session with a constantly
    updating program (an agent UI, a log) on screen pushed it to 40–90%, which
    was initially mistaken for a rendering-path cost. Measure with a new, empty
    session and a fixed synthetic workload.
  - Only one app instance at a time; make sure the previous Wine has fully
    exited (`wineserver -k` then wait).
  - Rex's `[render] frames: … full, … partial, … skipped` counters only print
    with the self-check on, so check partial presenting in a separate run.

### 9.4 Settings and responsiveness (build 893)

Measured with [bench/](../bench/) (or the scripts it was made from) on one
machine: build 893 (`0.1.1-preview.60`), Wine 11.23 Staging and DXVK, niri,
an NVIDIA RTX 4080, the window fullscreen at 3840×2160 and 60 Hz with four
panes, and a private Rex server. Each configuration ran twice, in opposite
orders. The full tables are in
[bench/results/](../bench/results/2026-12-19-rtx4080-niri-4k.md).

- **CPU** is the app's, as in §9.3. It's far below §9.3's numbers, which
  came from earlier builds and settings and weren't compared in one setup.
- **Frames:** a Vulkan layer logs the time of every present.
- **Latency:** the layer also hashes the top of the typing pane in every
  frame, so the first new hash after a key is the first frame that shows
  it. Keys came through `rex send` and through wtype (the keyboard path).
  The compositor and display come on top.

Findings:

- **Vsync is a trade-off.** Off (what rex-wine seeds), the app used less CPU
  under load: 19.5% instead of 23.9% with every pane busy, 19% instead of
  23% under a flood, where frame times were also more even (99th percentile
  ~21 ms instead of ~27 ms). On, a key showed up sooner: 14.5 ms instead of
  22.8 ms through the keyboard when idle (wtype itself takes ~9 ms), 15.5
  instead of 23.8 ms for `j` in `less`, but only ~2 ms sooner with every
  pane busy (31 vs 33 ms). With vsync on, a few keyboard probes took
  ~0.5 s; most or all of them were probably a detection artifact, but that
  isn't settled.
- **Cursor blink is the only idle redraw** (2 frames/s). Off, the idle app
  presents nothing and uses no measurable CPU (0.3–0.5% otherwise).
- **Tiled rendering, animations, smooth scrolling, the cursor trail,
  transparency and blur made no measurable difference** to CPU, frame times
  or when a key first shows up, alone or together.
- **Frame rate isn't a responsiveness metric.** With four pagers following
  growing files, runs of the same configuration landed at either ~59 or
  ~40 fps, independent of the settings; and with animations off the app
  presents fewer frames by design.
- **Not measured:** when the screen settles after a change. Animations, the
  cursor trail and smooth scrolling don't delay the first frame, but the
  motion after it takes longer; typing in Neovim and OpenCode subjectively
  felt slightly less responsive with them on. GPU load, the compositor's
  and display's latency, mouse scrolling and resizing weren't measured
  either.
- **Gotchas:**
  - Output that repeats with a period that divides the scroll (e.g.
    `seq 1 20` in a loop) scrolls into identical frames, and the app then
    stops presenting; the window looks frozen though it isn't. Use output
    that changes, e.g. an increasing count.
  - A headless compositor (sway with `WLR_BACKENDS=headless`) understated
    the app's CPU several times over, with builds 879 and 893 alike, so it
    isn't a substitute for a real one.
  - Hashing frames costs the app CPU, so measure CPU in separate runs.

## 10. Fonts

- **Wine can't draw the bold faces of Inter's `.ttc` collection**: bold UI text
  rendered as boxes. Inter's variable font ("Inter Variable") works. Prefer
  single-face `.ttf`/variable fonts for the UI font.
- Fonts installed on the Linux side were usable by name in the app (a Nerd Font
  for both terminal and UI worked). A fallback list such as
  `fallback_fonts = Symbols Nerd Font Mono, Noto Color Emoji` covers icons and
  emoji.
- **The default fonts don't exist under Wine.** The app defaults to
  `font_family = Cascadia Mono` and `ui_font_family = Segoe UI`. In a fresh
  prefix neither is available, and the app logs `"Cascadia Mono" isn't
  installed or can't render text` and then draws **no text at all**: neither
  the UI nor the terminal. (A config that names installed fonts hides this.)
  - Fonts linked or copied into the prefix's `windows\Fonts` or into the app's
    own `fonts\` folder (which holds its bundled Symbols Nerd Font) were *not*
    picked up.
  - What works: Wine finds Linux fonts through fontconfig, so point
    `FONTCONFIG_FILE` at a file that includes the user's normal configuration
    and adds font directories (`<dir>…/share/fonts</dir>`). With Cascadia Code's
    directory added, "Cascadia Mono" works by name.
  - Segoe UI isn't free; a Wine font replacement
    (`HKCU\Software\Wine\Fonts\Replacements`, `Segoe UI` = `Inter Variable`)
    plus Inter's directory gives the UI a font.
  - The launcher does both (`bundledFonts`).

## 11. Key bindings when several clients share one server

This matters to anyone who runs Rex for Windows alongside another client
(e.g. rex-rune or a future native Linux client) against the same server.

- **The server's `init.lua` runs once for every client.** It runs at server
  start and on `rex config reload`, with no client involved; there is no way in
  the config to tell which client it's for. The only per-client information in
  Lua is `ctx.client_id`, passed to actions and to function bindings at
  key-press time (and function bindings aren't allowed in modes). See
  [Where Each Function Works](https://www.superlogical.com/rex/docs/reference/lua).
- **`rex.unbind` warns for defaults a client doesn't have.** `rex.unbind`
  removes bindings from the config *and* from the client's built-in defaults.
  A config written to clear one client's defaults makes another client log
  `[keymap] … nothing is bound to "ctrl+shift+b"` at startup, and binding an
  action only one client has logs `unknown action "client.toolbar.toggle"`.
  The keymap still installs; these are warnings only.
- **Binding a key already replaces the client default**, so unbinding first is
  only needed for keys you want to *free* for terminal programs.
- **Resolution order** (low → high): client built-in defaults → server config
  file → client-side settings/recorded shortcuts
  ([Keyboard Shortcuts](https://www.superlogical.com/rex/docs/customize/keyboard-shortcuts)).
  Consequences:
  - Rex for Windows' `[keybinds]` entries **beat the server config**. Its
    default `terminal_paste = ctrl+shift+v` silently overrode a server binding
    of Ctrl+Shift+V to a custom action. An empty `action =` in `config.ini`
    removes only that action's default, so it's safe.
  - rex-rune's `shortcuts.json` `{"keys": …, "action": null}` removes the key
    from **every lower layer, including the server config**, so it must only
    list keys the server config leaves unbound.
- **Recommended split:** keep `init.lua` for bindings shared by all clients, and
  clear each client's own defaults in that client's own settings file.
- **Inspecting:** `rex keymap` shows the server config's bindings; `rex -C
  <client> actions` lists a client's actions (Rex for Windows has some actions
  other clients don't and vice versa); the app logs
  `[keymap] installed N bindings from the server and M local ones, skipped K`.
- **List navigation:** `list_next` / `list_prev` (empty by default) move the
  selection in the app's lists, including the command palette. Binding them to
  Ctrl+N / Ctrl+P works, and those keys still reach the terminal when no list
  is open.

## 12. Remote hosts over SSH

Rex for Windows can add other Rex servers as `ssh://user@host[:port]` hosts.
Out of the box under Wine this fails with *"Rex couldn't find ssh on this
computer … no ssh on PATH or at C:\windows\System32\OpenSSH\ssh.exe"*.

### 12.1 What the app runs

- A probe: `ssh -T -o ClearAllForwardings=yes -o ForwardAgent=no
  -o ServerAliveInterval=15 -o ServerAliveCountMax=5 -o BatchMode=yes --
  ssh://user@host rex server status --json`, reading JSON from stdout.
- The tunnel: `ssh -N -T -o ExitOnForwardFailure=yes -o StreamLocalBindUnlink=yes
  -o StreamLocalBindMask=0177 -o ServerAliveInterval=15 -o ServerAliveCountMax=5
  -o BatchMode=yes -L 127.0.0.1:<port>:/run/user/<uid>/rex/server.sock --
  ssh://user@host`. The app **waits on this process; if it exits, the tunnel has
  failed.**
- `BatchMode=yes` means no password or passphrase prompts: authentication must
  come from an agent or an unencrypted key. The app's "SSH agent" setting
  (*System* or *Custom* with a socket path, passed as `SSH_AUTH_SOCK`) only
  chooses the agent; *System* defers to ssh's own config (`IdentityAgent`).
- The remote host needs `rex` on the PATH of **non-interactive** SSH commands.

### 12.2 Making the Linux `ssh` usable from Windows

- **Symlinking the Linux `ssh` in as `ssh.exe` isn't enough.** Wine *can* start
  a Linux ELF from a Windows program, and its output reaches a console or a
  file, but:
  - the caller gets **no usable process handle** (the app failed with
    `WaitForSingleObject: Invalid handle`), and
  - Wine **can't connect a Linux program to Windows pipes**: through a pipe its
    output was simply lost (`unexpected end of JSON input` on the probe).
- **Fix: a small Windows stand-in for `ssh.exe`** (`unix-exec.exe`, linked into
  `system32` as `ssh.exe`) that:
  1. listens on a Unix socket in `$XDG_RUNTIME_DIR` (Winsock `AF_UNIX`; the
     path is converted with Wine's `wine_get_dos_file_name`),
  2. starts a tiny **native** helper with Wine's `__wine_unix_spawnvp` (exported
     by Wine's `ntdll`; waits for the child and returns its exit status),
  3. the helper connects to the socket, `dup2`s it onto stdin/stdout and
     `execvp`s the real program, with `PR_SET_PDEATHSIG` so it dies with the
     Windows process (`ssh -N` never reads stdin, so it wouldn't notice
     otherwise),
  4. the Windows side relays its own stdin/stdout to the socket and exits with
     the program's exit status.
  The same program works for any Linux command, named after the link
  (`<name>.exe` runs `<name>` from the Linux PATH).
- **Limitation:** the program's stderr goes to Wine's stderr (the launcher's
  log), not back to the app, so the app's error dialog lacks ssh's own message
  ("Permission denied", host key problems). Check the launcher log.

### 12.3 SSH config gotchas

- **Connection multiplexing breaks the tunnel.** With `ControlMaster auto` /
  `ControlPersist` in the user's ssh config, the `ssh -N -L …` hands the forward
  to an existing master and **exits immediately with status 0**, which the app
  reports as `ssh tunnel failed … exit status 0`. Disable multiplexing for ssh
  started from Wine, e.g. at the *top* of `~/.ssh/config` (ssh uses the first
  value it finds):

  ```text
  Match exec "test -n \"$WINEPREFIX\""
    ControlMaster no
    ControlPath none
  ```

  (`WINEPREFIX` is in the environment of programs Wine starts.)

- **Use an ssh config alias for anything special.** Because of `BatchMode`, a
  host that needs a specific key, port or agent should be configured as a
  `Host` alias, and the app given `ssh://user@alias`. In our case the remote Rex
  port only accepted a dedicated key, and `ssh://user@host:port` offered the
  wrong keys and was refused (the same failure happened outside Wine).

- After fixing these, the Windows `rex.exe` under Wine listed the remote
  server's sessions over the tunnel, the app connected, and the tunnel's ssh
  exited cleanly with the app (no leftover processes or sockets).

## 13. Patching Wine without rebuilding all of it

A full Wine build is slow. Our patches only touch two **Unix-side** libraries,
`win32u.so` and `winewayland.so`, and `dwrite`, which has a Unix side
(`dwrite.so`) and a Windows side (`dwrite.dll`, 64-bit and 32-bit), so:

1. Build Wine with the extra patches but only those targets
   (`make dlls/win32u/win32u.so dlls/winewayland.drv/winewayland.so
   dlls/dwrite/dwrite.so dlls/dwrite/x86_64-windows/dwrite.dll
   dlls/dwrite/i386-windows/dwrite.dll`; in Nix: `overrideAttrs` with
   `buildFlags` set to those paths and an `installPhase` that installs just
   them). Configure and the build tools still run, but not the thousands of
   other modules. **~90 seconds.**
2. Copy the unpatched, **binary-cached** Wine (≈207 MB) and replace those files
   in `lib/wine/x86_64-unix/`, `x86_64-windows/` and `i386-windows/`.

Facts that make this safe and some limits:

- Use **exactly the same source, Staging patches and configure flags** as the
  cached Wine (overriding the same derivation does this). The `.text`,
  `.rodata` and `.data` sections of `win32u.so` and `winewayland.so` were
  **byte-identical** to those from a full patched build, with identical
  exported symbols; only non-code sections such as debug info differed.
- It must be a **copy, not symlinks or `WINEDLLPATH`**: Wine finds its libraries
  relative to its own binaries (`dll_dir` first, then `WINEDLLPATH`), and
  nixpkgs' `bin/wine` is a plain binary, not a wrapper with hard-coded paths.
- Our patches still applied cleanly on top of Staging even though Staging shifts
  `wayland_keyboard.c` by ~340 lines.
- **When it doesn't work:** patches to anything other modules share
  (`include/`, the wineserver protocol, `ntdll`) need a full rebuild, or Wine
  will be internally inconsistent. Windows-side (PE) DLLs can be swapped the
  same way; replace a library's two sides together, as `dwrite`'s share private
  structures (`unixlib.h`). Rule of thumb: if every file the patch touches is
  in a few `dlls/<name>/` directories and none is under `include/`, the partial
  build is viable.
- On Wine updates only the patched libraries rebuild; the rest is substituted.
- Pass through the base package's `meta` and `passthru`, and keep its `name`.

## 14. Wine prefix and process lifecycle

- **One prefix per user**, e.g. `$XDG_DATA_HOME/rex-wine/prefix`. Record the
  Wine store path used to create it and run `wineboot -u` when it changes
  (also when `system.reg` is missing).
- **A wineserver from an older Wine can't be stopped by a newer one.** When Wine
  changed, stop the old bridge (it keeps the old wineserver alive) before
  updating the prefix.
- **Scope process management to the prefix.** Several prefixes (or Proton games)
  may be running; find "our" processes by `WINEPREFIX=<path>` in
  `/proc/<pid>/environ`, never by name alone.
- **Shut Wine down when the last window closes.** The launcher waits for the
  app; when no `rexapp.exe` remains in the prefix it kills the bridge, after
  which Wine's own services exit by themselves. This is what lets the next start
  see new monitor layouts, and avoids an idle wineserver forever.
- **Useful environment:**
  - `WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree=;mshtml="`: no Linux menu
    entries/file associations, no Mono or Gecko install prompts.
  - plus `d3d11,dxgi=n` (DXVK) and `normaliz=n` (proxy).
  - `WINEDEBUG=-all` normally; `+loaddll` shows which DLL (native/builtin) loaded,
    `+keyboard` shows the modifier patch at work, `+dcomp` DirectComposition.
- **Re-create links on every start**: DXVK DLLs, the proxy DLL, `ssh.exe`, shell
  `.exe` links, palettes. `wineboot -u` may replace some of them.
- **Link before any Wine process starts.** `wineboot -u` returns while Wine's
  services are still running, and a Wine that was already running when the
  proxy was linked into `system32` didn't load it: the app's first start after
  creating or updating the prefix failed with `Library Normaliz.dll … not
  found` (exit status 53, no window), and the second start worked. Wait for
  `wineboot` to finish (`wineserver -w`), then link, then start any other Wine
  program (registry changes, the bridge, the app).
- **The Setup page.** On its first start the app shows Setup (*Install* or
  *Use as Portable App*). Under a package manager that's pointless; the app
  records that it asked in `HKCU\Software\Superlogical\Rex`,
  `InstallPrompted = 1`, so the launcher sets that once per prefix. A new
  client still gets Rex's own *Get Started* page in an "Onboarding" session.
- Verify the server socket exists before starting, with a clear message if not.

## 15. Testing techniques that worked

- **A scratch prefix and scratch app folder** (`XDG_DATA_HOME=/tmp/…`, a copy of
  the launcher pointing at a scratch config) to test without disturbing the
  user's running app, with a distinct `[client] label` so it's identifiable in
  `rex client ls`.
- **Fully stop Wine between runs** (`wineserver -k`, then wait until no process
  with that `WINEPREFIX` remains); otherwise results bleed between runs.
- **Find the app window** through the compositor's IPC (niri:
  `niri msg -j windows`, matching `app_id == "rexapp.exe"` and the PID's
  `WINEPREFIX`), then `screenshot-window`, `maximize-window-to-edges`,
  `move-window-to-monitor`, `focus-window`, `close-window`. Save and restore the
  user's focused window around any test that sends keys.
- **Drive the session from the CLI:** `rex new` / `--new-session` on the app for
  a fresh session, `rex send -s <id> --submit "<cmd>"` for workloads,
  `rex capture -s <id>` to read the screen, `rex kill` to clean up.
- **The Windows `rex.exe` under Wine** (`wine …\bin\rex.exe -S ssh://… ls`) tests
  the SSH path in seconds without the GUI.
- **CPU:** sample `utime+stime` from `/proc/<pid>/stat` over a fixed window; per
  thread (`/proc/<pid>/task/*`) with `voluntary_ctxt_switches` to spot
  busy-waking threads such as `dxvk-frame`.
- **Frames and latency:** a minimal Vulkan layer
  ([bench/layer](../bench/layer/presentlog.c), loaded with
  `VK_ADD_LAYER_PATH` and `VK_INSTANCE_LAYERS` for the test app only) that
  writes the `CLOCK_MONOTONIC` time of each `vkQueuePresentKHR` to a file,
  optionally with a hash of a region of the frame. It's the clock Python's
  `time.monotonic()` uses, so presents line up with the test's own events,
  e.g. the key that a new hash shows ([§9.4](#94-settings-and-responsiveness-build-893)).
- **A private Rex server:** `rex server run` with `HOME`, the `XDG_*`
  directories and `XDG_RUNTIME_DIR` all pointing into a scratch directory,
  so tests never touch the user's sessions. The app then needs
  `WAYLAND_DISPLAY` as an absolute path to the real compositor's socket.
  [bench/](../bench/) does both.
- **Image checks:** the standard deviation of a screenshot (ImageMagick
  `%[fx:standard_deviation]`) cheaply distinguishes a black window from a
  rendered one.
- **Don't touch the user's clipboard** in tests, or save and restore it.
- `cat -v` in the test terminal shows whether a key reached the program
  (e.g. `^N`).

## 16. Known limitations and open questions

- Tiled/partial rendering is unavailable with DXVK ([§9.2](#92-tiled-partial-rendering-and-directcomposition)).
- ssh's error messages don't reach the app's dialog ([§12.2](#122-making-the-linux-ssh-usable-from-windows)).
- Remote hosts start the remote account's login shell ([§5](#5-shells-and-sessions)).
- The Windows client's action list differs from other clients' (it lacked
  `client.search` and `client.pane_headers.toggle`, for example, and has its own
  extras); bindings in a shared server config to actions it lacks do nothing
  there. Compare with `rex -C <client> actions` after updates.
- The app logs `couldn't update the taskbar jump list` under Wine; harmless.
- One unexplained `skipped 2` in the keymap install log remained.
- Untested: monitors with different scales, the X11 driver beyond
  CPU, AMD/Intel GPUs, compositors other than niri (bug 1 in §7.2 depends on
  how many modes a compositor advertises per output, and maximize semantics
  differ), non-US keyboard layouts with a real AltGr (the §8.2 fix is designed
  to keep them working but wasn't tried).
- Clipboard: the app's own paste of text worked; large or non-text clipboard
  content wasn't explored.

## 17. How this flake implements it

| Part | Where | Notes |
| --- | --- | --- |
| The app | `pkgs/rex-wine-app` | Pinned by hash in `sources.json`; must already be in the Nix store (`rex-wine-fetch-app`), see [§3](#3-getting-and-pinning-the-app). |
| Patched Wine | `pkgs/wine-wayland-patched` | Rebuilds only the patched libraries, [§13](#13-patching-wine-without-rebuilding-all-of-it). Exposed on its own. |
| Bridge | `pkgs/rex-bridge` | [§4](#4-connecting-the-app-to-a-linux-rex-server) |
| `normaliz.dll` proxy | `pkgs/rex-normaliz-proxy` | [§7.4](#74-maximized-windows-the-work-area-problem-and-the-normalizdll-proxy) |
| `unix-exec` | `pkgs/rex-unix-exec` | [§12](#12-remote-hosts-over-ssh) |
| Launcher | `pkgs/rex-wine` | [§14](#14-wine-prefix-and-process-lifecycle); options are its `override` arguments. |
| Home Manager module | `modules/home-manager.nix` | `programs.rex-wine`, including the ssh block from [§12.3](#123-ssh-config-gotchas). |
| Updates | `scripts/update.py` | Verifies the signature and size, records the bundled server's version, checks the proxy's imports; see [updating](updating.md). |
| Benchmark | `bench/` | `rex-bench` (`nix run .#bench`) and its Vulkan layer, [§9.4](#94-settings-and-responsiveness-build-893). |

Defaults that proved right and are built in: DXVK, the updater off, the
Windows shells disabled, the tray off, and (seeded into a new `config.ini`)
vsync off, which trades a few ms of latency for less CPU
([§9.4](#94-settings-and-responsiveness-build-893)). The display driver is chosen from the session (`auto`): Wayland,
the tested path, when `WAYLAND_DISPLAY` is set, otherwise X11.

Requirements: a running Linux Rex server new enough for the pinned build,
working Vulkan drivers for DXVK, and optionally `ntsync`. The app is 64-bit;
nixpkgs' `wineWow64Packages.staging` is what was tested.

The Wine patches should be offered upstream; until then they stay minimal so
the two-library rebuild stays viable, and must be re-checked on each Staging
update. They touch only `win32u/sysparams.c` and
`winewayland.drv/{waylanddrv.h,wayland_output.c,window.c,wayland_keyboard.c}`.

## 18. References

Rex (Superlogical):

- [Rex](https://www.superlogical.com/rex) and the
  [Windows changelog](https://www.superlogical.com/rex/changelog?platform=windows)
- [Configuration file](https://www.superlogical.com/rex/docs/customize/config)
- [Lua API reference](https://www.superlogical.com/rex/docs/reference/lua)
  (where each function works, where Lua runs, `rex.bind`/`rex.unbind`)
- [Keyboard Shortcuts](https://www.superlogical.com/rex/docs/customize/keyboard-shortcuts)
  (resolution order), [Key Modes](https://www.superlogical.com/rex/docs/customize/key-modes)
- [Mac Settings](https://www.superlogical.com/rex/docs/reference/mac-settings)
  (closest published settings reference; shell/startup-command semantics)
- Docs index for agents: <https://www.superlogical.com/rex/docs/llms.txt>
- [rex-rune](https://github.com/shuv1337/rex-rune), a community Rex client
  (its `docs/shortcuts.md` documents layering and `shortcuts.json`)

Wine and graphics:

- [Wine source](https://gitlab.winehq.org/wine/wine), in particular
  `dlls/winewayland.drv/wayland_keyboard.c` (the modifiers FIXME),
  `dlls/win32u/sysparams.c`, and `dlls/ntdll/unix/loader.c` (DLL search order,
  `WINEDLLPATH`) and `process.c` (`__wine_unix_spawnvp`)
- [Wine Staging](https://gitlab.winehq.org/wine/wine-staging), patch set
  `dcomp-DCompositionCreateDevice2` (Wine bugs
  [54968](https://bugs.winehq.org/show_bug.cgi?id=54968),
  [58315](https://bugs.winehq.org/show_bug.cgi?id=58315),
  [59631](https://bugs.winehq.org/show_bug.cgi?id=59631); upstream
  [MR 9839](https://gitlab.winehq.org/wine/wine/-/merge_requests/9839))
- [Building Wine (Shared WoW64)](https://wiki.winehq.org/Building_Wine#Shared_WoW64)
- [DXVK](https://github.com/doitsujin/dxvk) and its
  [`dxvk.conf`](https://github.com/doitsujin/dxvk/blob/master/dxvk.conf)
  (`dxgi.enableDummyCompositionSwapchain`, `dxgi.hideNvidiaGpu`,
  `dxvk.latencySleep`, `dxgi.maxFrameLatency`)
- [NT synchronization primitive driver (ntsync)](https://docs.kernel.org/userspace-api/ntsync.html)
- nixpkgs Wine packaging: `pkgs/applications/emulators/wine/` (`base.nix`,
  `builder-wow.sh`)

Wayland and tools:

- [`wl_keyboard`](https://wayland.app/protocols/wayland#wl_keyboard) (`modifiers`
  event), [virtual keyboard protocol](https://wayland.app/protocols/virtual-keyboard-unstable-v1)
- [wtype](https://github.com/atx/wtype)
- [niri IPC](https://github.com/YaLTeR/niri/wiki/IPC) (`niri msg`)
- OpenSSH: `ssh_config(5)` (`ControlMaster`, `Match exec`, `BatchMode`)
