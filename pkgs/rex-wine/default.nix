# Rex for Windows under Wine, using the native Linux Rex server instead of the
# Windows server it bundles.
#
# `rex-wine` keeps a Wine prefix under $XDG_DATA_HOME/rex-wine in step with
# this Wine and DXVK, links in the helpers (bridge, normaliz.dll proxy,
# ssh.exe, shells), starts the bridge, then the app, and stops Wine when the
# last app window closes.
#
# `settings` are Rex config keys (as in the app's default_config.ini, with
# `section.key` names) passed as --config: flags on every start, so they win
# over the app's own config.ini, which stays the app's to write.
{
  lib,
  writeShellApplication,
  writeText,
  makeDesktopItem,
  symlinkJoin,
  coreutils,
  findutils,
  procps,
  util-linux,
  gnugrep,
  gawk,
  dxvk,
  fontconfig,
  cascadia-code,
  inter,
  wine-wayland-patched,
  rex-wine-app,
  rex-bridge,
  rex-normaliz-proxy,
  rex-unix-exec,
  rex-vulkan-check,
  rex-wayland-scale,
  mesa,
  # This flake, for the commands printed when there are no GPU drivers.
  pinnedFlake ? "github:b0o/rex-wine-flake",
  # Forced settings, as { "section.key" = value; }; a list becomes [a, b].
  settings ? {},
  # More arguments for the app, before the command line's.
  extraArgs ? [],
  # Environment variables to set, unless already set.
  environment ? {},
  # Wine's display driver: "wayland" (native), "x11", or "auto" (Wayland when
  # WAYLAND_DISPLAY is set, otherwise X11 when DISPLAY is). REX_WINE_DRIVER
  # overrides it for one start.
  driver ? "auto",
  # The directory for the Wine prefix, logs and state (absolute); null is
  # $XDG_DATA_HOME/rex-wine.
  dataDir ? null,
  # A directory outside the prefix to keep the app's own folder (config.ini and
  # the rest) in (absolute). The launcher links the prefix's folder to it on
  # every start.
  appDir ? null,
  # config.ini's contents when there is none yet; the app owns it afterwards.
  initialConfig ? builtins.readFile ./initial-config.ini,
  # Color palettes to install, as { name = "file contents" or a path; }.
  palettes ? {},
  # Linux programs made visible to the app as C:\windows\system32\<name>.exe.
  # Before it creates a session or window, the app checks on the Windows side
  # that the shell's program exists, and falls back to powershell.exe (which
  # the Linux server can't run) when it doesn't. The session itself runs the
  # program on the server, by name.
  windowsCommands ? [],
  # A shell (by its name on PATH) to link, list and use for new terminals;
  # null leaves default_shell to config.ini.
  defaultShell ? "bash",
  # Arguments for defaultShell, as in [ "-l" ].
  defaultShellArgs ? [],
  # The Linux Rex server's socket; null is $XDG_RUNTIME_DIR/rex/server.sock.
  # REX_WINE_SOCKET overrides it for one start.
  socket ? null,
  # "dxvk" (Direct3D 11 on Vulkan) or "wined3d" (Wine's, on OpenGL).
  # REX_WINE_RENDERER overrides it for one start.
  renderer ? "dxvk",
  # Bring Mesa's Vulkan drivers (AMD, Intel, nouveau, software) for when the
  # system has none that programs from Nix can use, as on distros other than
  # NixOS. Off, as they're large and the system normally provides drivers.
  bundledMesa ? false,
  # How much larger to draw the app: a number, such as 1.5, or "auto" for the
  # highest scale of the monitors (with the Wayland driver; 1 with X11). It's
  # Wine's DPI, which is the same for every monitor. REX_WINE_SCALE overrides
  # it for one start.
  scale ? "auto",
  # Use the normaliz.dll proxy that hides the maximized state from the app.
  # REX_WINE_HIDE_MAXIMIZED=1 or 0 overrides it for one start.
  hideMaximized ? true,
  # WINEDEBUG's default.
  wineDebug ? "-all",
  # Wine drivers not to load. These mirror Bluetooth, USB and HID devices
  # into the registry, which the app doesn't need (keyboard and mouse come
  # through the display driver); Bluetooth's grew it to hundreds of MB.
  disabledWineDrivers ? ["winebth.sys" "winebus.sys" "winehid.sys" "wineusb.sys"],
  # Make the app's default fonts available: Cascadia Mono for terminals, and
  # Inter Variable in place of Segoe UI (which isn't free). Without them, and
  # without fonts named in config.ini, the app draws no text at all.
  bundledFonts ? true,
  # The desktop entry: whether to install it, its name, and its icon (a name
  # from the icon theme, or a path). "rex-wine" is the app's own icon.
  desktopEntry ? true,
  desktopName ? "Rex (Windows)",
  icon ? "rex-wine",
}:
assert lib.elem driver ["auto" "x11" "wayland"];
assert lib.elem renderer ["dxvk" "wined3d"];
assert lib.assertMsg (scale == "auto" || ((lib.isInt scale || lib.isFloat scale) && scale >= 1 && scale <= 5)) "rex-wine: scale must be \"auto\" or a number from 1 to 5";
assert lib.assertMsg (dataDir == null || lib.hasPrefix "/" dataDir) "rex-wine: dataDir must be an absolute path";
assert lib.assertMsg (appDir == null || lib.hasPrefix "/" appDir) "rex-wine: appDir must be an absolute path";
assert lib.assertMsg (lib.all lib.strings.isValidPosixName (lib.attrNames environment))
"rex-wine: environment names must be valid variable names";
let
  app = rex-wine-app;
  # Not an argument: callPackage would fill it with nixpkgs' (unpatched) wine.
  wine = wine-wayland-patched;

  # Settings rex-wine forces (forced-settings.json):
  # - updater: Nix owns the version, so the updater is off, whatever
  #   `settings` says. updaterOlderBuilds has keys older builds use instead,
  #   which newer ones report as unknown.
  # - defaults: compositors often have no tray for the app, and the server is
  #   Linux, so Windows shells can't start. `settings` can change these.
  # The update script fails on a new build whose own defaults lack any key of
  # updater or defaults.
  forced = lib.importJSON ./forced-settings.json;
  # The app splits a command into arguments the Windows way: quote those with
  # spaces or quotes.
  winQuote = a:
    if a != "" && builtins.match ".*[ \t\"].*" a == null
    then a
    else "\"${lib.replaceStrings ["\""] ["\\\""] a}\"";
  shellSettings = lib.optionalAttrs (defaultShell != null) {
    "default_shell" = defaultShell;
    "shells.${defaultShell}.name" = defaultShell;
    "shells.${defaultShell}.command" = lib.concatMapStringsSep " " winQuote ([defaultShell] ++ defaultShellArgs);
  };

  toValue = v:
    if lib.isBool v
    then lib.boolToString v
    else if lib.isList v
    then "[${lib.concatMapStringsSep ", " toValue v}]"
    else toString v;
  configFlags =
    lib.mapAttrsToList (k: v: "--config:${k}=${toValue v}") (forced.defaults // shellSettings // settings // forced.updaterOlderBuilds // forced.updater);

  commands = lib.unique (windowsCommands ++ lib.optional (defaultShell != null) defaultShell);

  # Text becomes a file; a path (in the store or not) is linked as it is.
  isPathLike = p: lib.isPath p || lib.isDerivation p || (lib.isString p && lib.hasPrefix "/" p && !lib.hasInfix "\n" p);
  paletteFiles =
    lib.mapAttrs (name: p:
      if isPathLike p
      then p
      else writeText "rex-palette-${name}.ini" p)
    palettes;

  # Wine finds Linux fonts through fontconfig: add these to the user's own.
  fontDirs = [cascadia-code inter];

  mesaDrivers =
    lib.concatMapStringsSep ":" (name: "${mesa}/share/vulkan/icd.d/${name}_icd.x86_64.json")
    ["radeon" "intel" "intel_hasvk" "nouveau" "virtio" "lvp"];

  # `wine reg add` arguments.
  registry =
    [
      # Nix installs the app, so skip its Setup page (install or portable),
      # which it otherwise shows on the first start.
      ["HKCU\\Software\\Superlogical\\Rex" "/v" "InstallPrompted" "/t" "REG_DWORD" "/d" "1"]
    ]
    ++ lib.optional bundledFonts
    # Segoe UI, the app's default UI font, isn't free.
    ["HKCU\\Software\\Wine\\Fonts\\Replacements" "/v" "Segoe UI" "/d" "Inter Variable"];
  registryKey = builtins.hashString "sha256" (builtins.toJSON registry);

  initialConfigFile = writeText "rex-wine-initial-config.ini" initialConfig;

  # Unset uses the build's default, 0 turns it off, anything else on.
  boolEnv = var: default: ''
    case ''${${var}-} in
    "") ${var}=${lib.optionalString default "1"} ;;
    0) ${var}= ;;
    esac
  '';

  launcher = writeShellApplication {
    name = "rex-wine";
    runtimeInputs = [wine coreutils findutils procps util-linux gnugrep gawk];
    text = ''
      data=${
        if dataDir != null
        then lib.escapeShellArg dataDir
        else "\${XDG_DATA_HOME:-$HOME/.local/share}/rex-wine"
      }
      socket=''${REX_WINE_SOCKET:-${
        if socket != null
        then lib.escapeShellArg socket
        else "\${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/rex/server.sock"
      }}
      export WINEPREFIX=$data/prefix
      export WINEDEBUG=''${WINEDEBUG:-${wineDebug}}
      ${lib.concatStrings (lib.mapAttrsToList (name: value: ''
          [ -n "''${${name}+set}" ] || export ${name}=${lib.escapeShellArg value}
        '')
        environment)}      # No Linux menu entries or file associations, no Mono or Gecko prompts,
      # and not the drivers in disabledWineDrivers.
      export WINEDLLOVERRIDES=${lib.escapeShellArg (lib.concatStringsSep ";" (["winemenubuilder.exe=d" "mscoree=" "mshtml="] ++ map (drv: "${drv}=d") disabledWineDrivers))}
      # Set inside Rex terminals, where they point at that terminal's server.
      unset REX_SERVER REX_SESSION REX_BLOCK REX_CLIENT REX_RUNTIME_DIR

      # Processes matching $1 that run in this prefix.
      prefix_pids() {
        local pid
        for pid in $(pgrep -f "$1" || true); do
          if tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | grep -qxF "WINEPREFIX=$WINEPREFIX"; then
            echo "$pid"
          fi
        done
      }

      case ''${1-} in
      --stop)
        exec wineserver -k
        ;;
      --wine)
        shift
        exec wine "$@"
        ;;
      esac

      mkdir -p "$data"

      ${lib.optionalString (lib.elem "winebth.sys" disabledWineDrivers) ''
        # Wine's Bluetooth driver copies every device the system sees into the
        # registry. Nearby devices that keep changing their addresses grew it
        # to hundreds of MB over a few days, and wineserver stalls the app for
        # seconds each time it saves it. With the driver off, this removes the
        # devices it added, while no Wine runs in the prefix.
        reg=$WINEPREFIX/system.reg
        if [ -f "$reg" ] && [ -z "$(prefix_pids wineserver)" ] && grep -q WINEBTH "$reg"; then
          awk '/^\[/ { skip = index($0, "WINEBTH") > 0 } !skip' "$reg" >"$reg.tmp"
          mv "$reg.tmp" "$reg"
          echo "rex-wine: removed Wine's Bluetooth devices from the registry" >&2
        fi
      ''}

      driver=''${REX_WINE_DRIVER:-${driver}}
      if [ "$driver" = auto ]; then
        if [ -n "''${WAYLAND_DISPLAY-}" ]; then
          driver=wayland
        elif [ -n "''${DISPLAY-}" ]; then
          driver=x11
        else
          echo "rex-wine: no Wayland or X11 display found (WAYLAND_DISPLAY and DISPLAY are unset)" >&2
          exit 1
        fi
      fi
      case $driver in
      x11)
        if [ -z "''${DISPLAY-}" ]; then
          echo "rex-wine: the x11 driver needs DISPLAY" >&2
          exit 1
        fi
        ;;
      wayland)
        if [ -z "''${WAYLAND_DISPLAY-}" ]; then
          echo "rex-wine: the wayland driver needs WAYLAND_DISPLAY" >&2
          exit 1
        fi
        # Without DISPLAY, Wine uses its Wayland driver.
        unset DISPLAY
        ;;
      *)
        echo "rex-wine: REX_WINE_DRIVER must be auto, wayland or x11" >&2
        exit 1
        ;;
      esac
      # A running Wine keeps the driver it started with, so switching restarts
      # it (closing Rex if it's open).
      if [ "$(cat "$data/driver" 2>/dev/null)" != "$driver" ]; then
        wineserver -k 2>/dev/null || true
        wineserver -w 2>/dev/null || true
        echo "$driver" >"$data/driver"
      fi

      ${lib.optionalString bundledFonts ''
        base=''${FONTCONFIG_FILE:-/etc/fonts/fonts.conf}
        [ -e "$base" ] || base=${fontconfig.out}/etc/fonts/fonts.conf
        cat >"$data/fonts.conf" <<EOF
        <?xml version="1.0"?>
        <!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
        <fontconfig>
          <include ignore_missing="yes">$base</include>
        ${lib.concatMapStrings (d: "  <dir>${d}/share/fonts</dir>\n") fontDirs}</fontconfig>
        EOF
        export FONTCONFIG_FILE=$data/fonts.conf
      ''}
      # Direct3D 11 on Vulkan, or Wine's own on OpenGL.
      renderer=''${REX_WINE_RENDERER:-${renderer}}
      case $renderer in
      dxvk | wined3d) ;;
      *)
        echo "rex-wine: REX_WINE_RENDERER must be dxvk or wined3d" >&2
        exit 1
        ;;
      esac
      # Without a Vulkan driver, DXVK (and so the app) can't draw anything, so
      # say what to do instead. Drivers set up in any way count: this looks
      # for them like Wine does.
      if [ "$renderer" = dxvk ]; then
        gpu=0
        ${lib.getExe rex-vulkan-check} >/dev/null 2>&1 || gpu=$?
        ${lib.optionalString bundledMesa ''
        if [ "$gpu" != 0 ]; then
          export VK_DRIVER_FILES=${mesaDrivers}
          gpu=0
          ${lib.getExe rex-vulkan-check} >/dev/null 2>&1 || gpu=$?
        fi
      ''}
        case $gpu in
        0) ;;
        2) echo "rex-wine: Vulkan found no GPU, only software rendering, so Rex will be slow" >&2 ;;
        *)
          cat >&2 <<'EOF'
      rex-wine: Vulkan found no GPU driver.

      On distros other than NixOS, programs from Nix can't find the system's
      drivers by themselves. Either:

        - with Home Manager, set targets.genericLinux.enable = true, switch, and
          run the sudo command it prints (this also covers NVIDIA's driver); or

        - for AMD and Intel GPUs, run rex-wine with its own drivers:

            nix run ${pinnedFlake}#with-mesa

      See https://github.com/b0o/rex-wine-flake#other-distros
      EOF
          exit 1
          ;;
        esac
      fi

      # Create the prefix, or update it when Wine changes. A wineserver from
      # an older Wine can't be stopped by this one, so stop its bridge.
      if [ "$(cat "$data/wine" 2>/dev/null)" != ${wine} ] || [ ! -f "$WINEPREFIX/system.reg" ]; then
        prefix_pids 'rex-bridge\.exe' | xargs -r kill || true
        echo "rex-wine: preparing the Wine prefix in $WINEPREFIX" >&2
        wineboot -u >"$data/wineboot.log" 2>&1
        # Let that Wine finish and exit: a Wine already running doesn't see
        # the DLLs linked into system32 below, and the app's first start
        # would fail to load normaliz.dll.
        wineserver -w
        echo ${wine} >"$data/wine"
      fi
      # The app's folder: kept outside the prefix when appDir is set, so a new
      # prefix starts with the same settings. A real folder already in its
      # place (made by the app or an older launcher) is set aside, not lost.
      # shellcheck disable=SC2034 # unused without appDir, initialConfig and palettes
      rexdir=$WINEPREFIX/drive_c/users/$USER/AppData/Local/Superlogical/Rex
      ${lib.optionalString (appDir != null) ''
        appdir=${lib.escapeShellArg appDir}
        mkdir -p "$appdir" "$(dirname "$rexdir")"
        if [ "$(readlink "$rexdir" 2>/dev/null)" != "$appdir" ]; then
          if [ -e "$rexdir" ] || [ -L "$rexdir" ]; then
            aside=$rexdir.replaced-$(date +%Y%m%d-%H%M%S)
            mv "$rexdir" "$aside"
            echo "rex-wine: moved the prefix's own Rex folder to $aside" >&2
          fi
          ln -s "$appdir" "$rexdir"
        fi
      ''}
      ${lib.optionalString (initialConfig != "") ''
        # Seeded once; the app (and its Settings page) owns it afterwards.
        if [ ! -e "$rexdir/config.ini" ]; then
          mkdir -p "$rexdir"
          install -m644 ${initialConfigFile} "$rexdir/config.ini"
        fi
      ''}
      # The palettes and commands linked, listed in $data/links so that those
      # no longer configured are removed.
      links=()
      ${lib.concatStrings (lib.mapAttrsToList (name: file: ''
          mkdir -p "$rexdir/palettes"
          ln -sfn ${lib.escapeShellArg "${file}"} "$rexdir/palettes/${name}.ini"
          links+=("$rexdir/palettes/${name}.ini")
        '')
        paletteFiles)}

      # The app runs ssh.exe for ssh:// hosts; this runs the Linux ssh.
      ln -sfn ${rex-unix-exec}/bin/unix-exec.exe "$WINEPREFIX/drive_c/windows/system32/ssh.exe"

      commands=(${lib.escapeShellArgs commands})
      for cmd in "''${commands[@]}"; do
        if path=$(command -v "$cmd"); then
          ln -sfn "$path" "$WINEPREFIX/drive_c/windows/system32/$cmd.exe"
          links+=("$WINEPREFIX/drive_c/windows/system32/$cmd.exe")
        else
          echo "rex-wine: $cmd isn't on PATH, so new sessions can't use it" >&2
          # Keep a link from an earlier start: PATH may just be shorter now.
          if [ -L "$WINEPREFIX/drive_c/windows/system32/$cmd.exe" ]; then
            links+=("$WINEPREFIX/drive_c/windows/system32/$cmd.exe")
          fi
        fi
      done
      if [ -f "$data/links" ]; then
        while IFS= read -r old; do
          keep=
          for link in "''${links[@]}"; do
            if [ "$link" = "$old" ]; then keep=1; fi
          done
          if [ -z "$keep" ] && [ -L "$old" ]; then rm -f "$old"; fi
        done <"$data/links"
      fi
      printf '%s\n' "''${links[@]}" >"$data/links"

      # The renderer's DLLs: DXVK's, or Wine's own.
      if [ "$renderer" = dxvk ]; then
        for dll in d3d11 dxgi; do
          ln -sfn ${lib.getBin dxvk}/x64/$dll.dll "$WINEPREFIX/drive_c/windows/system32/$dll.dll"
        done
        WINEDLLOVERRIDES+=";d3d11,dxgi=n"
        export DXVK_LOG_LEVEL=''${DXVK_LOG_LEVEL:-none}
      else
        WINEDLLOVERRIDES+=";d3d11,dxgi=b"
      fi

      # The proxy normaliz.dll hides the maximized state from the app, or
      # Wine's own doesn't. Wine looks in system32 before the app's folder and
      # finds its builtin's placeholder there, so it goes in system32 in its
      # place, like DXVK's (wineboot puts the placeholder back when Wine
      # changes).
      ${boolEnv "REX_WINE_HIDE_MAXIMIZED" hideMaximized}
      if [ -n "$REX_WINE_HIDE_MAXIMIZED" ]; then
        ln -sfn ${rex-normaliz-proxy}/lib/normaliz.dll "$WINEPREFIX/drive_c/windows/system32/normaliz.dll"
        WINEDLLOVERRIDES+=";normaliz=n"
      else
        WINEDLLOVERRIDES+=";normaliz=b"
      fi

      # Registry settings, applied once per prefix (after the links above:
      # this starts Wine).
      if [ "$(cat "$data/registry" 2>/dev/null)" != ${lib.escapeShellArg registryKey} ]; then
        ${lib.concatMapStrings (r: ''
          wine reg add ${lib.escapeShellArgs r} /f >/dev/null 2>&1
        '')
        registry}
        echo ${lib.escapeShellArg registryKey} >"$data/registry"
      fi

      if [ ! -S "$socket" ]; then
        echo "rex-wine: no Rex server at $socket; start your Rex server, or set REX_WINE_SOCKET" >&2
        exit 1
      fi

      # One bridge serves every Rex in the prefix; a second one just reports
      # ready and exits. It stops when the last Rex does (below). A launcher
      # holds this lock from starting the bridge until its Rex runs, and a
      # launcher whose Rex has closed takes it before deciding the bridge is
      # unused; otherwise it could stop the bridge of a Rex that's starting.
      exec {lock}>"$data/launch.lock"
      flock "$lock"

      # The scale, as Wine's DPI (96 is 100%). Wine's Wayland driver doesn't
      # enlarge windows on scaled monitors, so the app would look too small.
      # Wine reads it when it starts, so this leaves a running Rex alone.
      scale=''${REX_WINE_SCALE:-${toString scale}}
      logpixels=$(awk '
        /^\[/ { desktop = index($0, "[Control Panel\\\\Desktop]") == 1 }
        desktop && sub(/^"LogPixels"=dword:/, "") { print }
      ' "$WINEPREFIX/user.reg")
      dpi=$((16#''${logpixels:-60}))
      if [ "$scale" = auto ]; then
        if [ "$dpi" != 96 ] && [ "$(cat "$data/dpi" 2>/dev/null)" != "$dpi" ]; then
          # Set by hand, such as in winecfg: keep it.
          scale=
        elif [ "$driver" = wayland ]; then
          scale=$(${lib.getExe rex-wayland-scale}) || scale=
        else
          scale=1
        fi
      elif ! [[ $scale =~ ^[1-5](\.[0-9]+)?$ ]]; then
        echo "rex-wine: REX_WINE_SCALE must be auto or a number from 1 to 5" >&2
        exit 1
      fi
      if [ -n "$scale" ] && [ -z "$(prefix_pids 'rexapp\.exe')" ]; then
        new=$(awk -v scale="$scale" 'BEGIN { dpi = int(scale * 96 + 0.5); print dpi < 96 ? 96 : dpi }')
        if [ "$new" != "$dpi" ]; then
          wine reg add 'HKCU\Control Panel\Desktop' /v LogPixels /t REG_DWORD /d "$new" /f >/dev/null 2>&1
          # The Wine that just started still has the old one.
          wineserver -k || true
          wineserver -w
          echo "$new" >"$data/dpi"
        fi
      fi

      ready=$data/bridge.ready
      rm -f "$ready"
      setsid wine ${rex-bridge}/bin/rex-bridge.exe --socket "$socket" --ready "Z:''${ready//\//\\}" \
        >>"$data/bridge.log" 2>&1 </dev/null &
      for _ in $(seq 200); do
        [ -e "$ready" ] && break
        sleep 0.05
      done
      if [ ! -e "$ready" ]; then
        echo "rex-wine: the bridge didn't start; see $data/bridge.log" >&2
        exit 1
      fi
      rm -f "$ready"

      # Release the lock once a Rex runs (or after 10 s), from the background,
      # so the app itself runs in the foreground (e.g. for Ctrl-C).
      (
        for _ in $(seq 200); do
          [ -n "$(prefix_pids 'rexapp\.exe')" ] && break
          sleep 0.05
        done
        flock -u "$lock"
      ) &
      status=0
      wine ${app}/libexec/rex-wine/rexapp.exe ${lib.escapeShellArgs (configFlags ++ extraArgs)} "$@" || status=$?

      # When the last Rex closes, stop the bridge. Wine's own services then
      # exit by themselves, so the next start is a fresh Wine that sees the
      # current monitors.
      flock "$lock"
      if [ -z "$(prefix_pids 'rexapp\.exe')" ]; then
        prefix_pids 'rex-bridge\.exe' | xargs -r kill || true
      fi
      exit "$status"
    '';
  };

  # Included at the top of ~/.ssh/config (by the Home Manager module, or by
  # hand), so ssh started from Wine never shares connections.
  sshConfig = writeText "rex-wine-ssh_config" ''
    # For ssh:// hosts, Rex for Windows runs `ssh -N -L …` (the Linux ssh,
    # through rex-wine's ssh.exe) and treats its exit as the tunnel failing.
    # A shared connection makes that ssh hand the forward to the master and
    # exit, so don't share connections for ssh started from Wine.
    Match exec "test -n \"$WINEPREFIX\""
      ControlMaster no
      ControlPath none
  '';

  desktopItem = makeDesktopItem {
    name = "rex-wine";
    inherit desktopName;
    # A path is copied to the store.
    icon =
      if lib.isPath icon
      then "${icon}"
      else icon;
    genericName = "Terminal";
    comment = "Rex for Windows under Wine, using this machine's Rex server";
    exec = "rex-wine %U";
    categories = ["System" "TerminalEmulator"];
    # Wine names a window's class after the executable.
    startupWMClass = "rexapp.exe";
  };
in
  symlinkJoin {
    pname = "rex-wine";
    inherit (app) version;
    paths = [launcher app] ++ lib.optional desktopEntry desktopItem;
    passthru = {
      inherit app launcher wine configFlags sshConfig;
      bridge = rex-bridge;
      normalizProxy = rex-normaliz-proxy;
      unixExec = rex-unix-exec;
    };
    meta = {
      description = "Rex for Windows under Wine, backed by the native Linux Rex server";
      homepage = "https://www.superlogical.com/rex";
      license = lib.licenses.unfree;
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
      platforms = ["x86_64-linux"];
      mainProgram = "rex-wine";
    };
  }
