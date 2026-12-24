# Home Manager module for rex-wine: Rex for Windows under Wine, backed by the
# Linux Rex server.
{self}: {
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.programs.rex-wine;
  inherit (lib) mkOption types literalExpression;

  scalar = types.oneOf [types.bool types.int types.float types.str];

  toIni = attrs:
    lib.concatStrings (lib.mapAttrsToList (k: v: "${k} = ${
        if lib.isList v
        then "[${lib.concatStringsSep ", " v}]"
        else toString v
      }\n")
      attrs);

  palette = types.oneOf [
    types.path
    types.lines
    (types.attrsOf (types.either types.str (types.listOf types.str)))
  ];

  app =
    if cfg.app.hash == null
    then cfg.package.app
    else
      cfg.package.app.override {
        inherit (cfg.app) hash;
        version = cfg.app.version;
      };
in {
  options.programs.rex-wine = {
    enable = lib.mkEnableOption "Rex for Windows under Wine, backed by the Linux Rex server";

    package = mkOption {
      type = types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.rex-wine;
      defaultText = literalExpression "rex-wine-flake.packages.\${system}.rex-wine";
      example = literalExpression "pkgs.rexWinePackages.rex-wine";
      description = ''
        The rex-wine package; the options below override it. The default is
        built with this flake's nixpkgs, so your overlays and nixpkgs config
        don't apply to it. To build it with yours, use the flake's overlay
        and `pkgs.rexWinePackages.rex-wine`; your nixpkgs must then allow the
        unfree `rexapp.exe`, `rex-wine-app` and `rex-wine`.
      '';
    };

    finalPackage = mkOption {
      type = types.package;
      readOnly = true;
      description = "The rex-wine package with these options applied.";
    };

    app = {
      hash = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
        description = ''
          The SRI hash of a Rex for Windows build to use instead of the pinned
          one. Add the build to the Nix store with fetch-app (the
          `nix run …#fetch-app` command shown when a build is missing), which
          prints its hash. null uses the pinned build.
        '';
      };
      version = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "0.1.1-830";
        description = "A version for that build, only used in the package's name.";
      };
    };

    driver = mkOption {
      type = types.enum ["auto" "wayland" "x11"];
      default = "auto";
      description = ''
        Wine's display driver: Wine's native Wayland driver (patched for
        several monitors and virtual keyboards), or X11. "auto" uses Wayland
        when WAYLAND_DISPLAY is set, and X11 otherwise. REX_WINE_DRIVER
        overrides it for one start.
      '';
    };

    settings = mkOption {
      type = types.attrsOf (types.either scalar (types.listOf types.str));
      default = {};
      example = {
        "client.label" = "laptop-wine";
        "win32.show_tray_icon" = true;
        fallback_fonts = ["Noto Color Emoji" "Symbols Nerd Font"];
      };
      description = ''
        Rex for Windows settings (`section.key` names from the app's
        default_config.ini) passed as `--config:` flags on every start. They
        win over config.ini and the app's Settings page, which can't change
        them, so keep them to values that must be forced; use
        {option}`initialConfig` or config.ini for the rest. These override
        rex-wine's own forced settings (the tray is off), except that the
        updater stays off. Lists are passed as `[a, b]`.
      '';
    };

    extraArgs = mkOption {
      type = types.listOf types.str;
      default = [];
      description = "More arguments for the app, before those given to `rex-wine`.";
    };

    environment = mkOption {
      type = types.attrsOf types.str;
      default = {};
      example = {
        DXVK_HUD = "fps";
        DXVK_CONFIG = "dxgi.enableDummyCompositionSwapchain = True";
      };
      description = ''
        Environment variables `rex-wine` sets, unless they're already set in
        its environment.
      '';
    };

    initialConfig = mkOption {
      type = types.lines;
      default = builtins.readFile ../pkgs/rex-wine/initial-config.ini;
      defaultText = literalExpression "vsync off (pkgs/rex-wine/initial-config.ini)";
      description = ''
        config.ini's contents when there is none yet. It's written once and
        never again, so later changes here don't reach an existing config.ini.
        An empty string writes nothing.
      '';
    };

    appDir = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = literalExpression ''"''${config.xdg.configHome}/rex-wine"'';
      description = ''
        A directory outside the Wine prefix to keep the app's own folder
        (config.ini, palettes, fonts, its data and a copy of the bundled
        server) in, so a new prefix keeps the settings. The prefix's folder is
        linked to it on every start; a folder already there is moved aside.
        null keeps it in the prefix.
      '';
    };

    defaultShell = mkOption {
      type = types.nullOr types.str;
      default = "bash";
      example = "nu";
      description = ''
        The shell new terminals run: a program name on the Linux PATH, without
        arguments (see {option}`defaultShellArgs`). rex-wine
        makes it visible to the app as `<name>.exe`, lists it as a shell and
        forces `default_shell` to it. The Linux server runs it. null leaves
        `default_shell` to config.ini (then list its program in
        {option}`windowsCommands`).
      '';
    };

    defaultShellArgs = mkOption {
      type = types.listOf types.str;
      default = [];
      example = ["-l"];
      description = "Arguments for {option}`defaultShell`.";
    };

    windowsCommands = mkOption {
      type = types.listOf types.str;
      default = [];
      example = ["zsh" "fish"];
      description = ''
        More programs (by their name on the Linux PATH) that config.ini's
        `default_shell` or `[shells.*]` sections use. The app only starts
        terminals with a program it can see on the Windows side, so these are
        linked into the prefix as `<name>.exe`.
      '';
    };

    palettes = mkOption {
      type = types.attrsOf palette;
      default = {};
      example = literalExpression ''
        {
          my_theme = {
            name = "My Theme";
            background = "#1e1e2e";
            foreground = "#cdd6f4";
            cursor = "#f5e0dc";
            cursor_text = "#1e1e2e";
            terminal_selection_background = "#585b70";
            terminal_selection_foreground = "#cdd6f4";
            colors = [ "#45475a" "#f38ba8" "#a6e3a1" "#f9e2af" "#89b4fa" "#f5c2e7" "#94e2d5" "#bac2de"
                       "#585b70" "#f38ba8" "#a6e3a1" "#f9e2af" "#89b4fa" "#f5c2e7" "#94e2d5" "#a6adc8" ];
          };
        }
      '';
      description = ''
        Color palettes installed in the app's palettes folder as `<name>.ini`:
        an attribute set of palette keys, the file's text, or a path. Choose
        one in the app's settings (e.g. `dark_theme_color_palette`).
      '';
    };

    socket = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = "/run/rex/server.sock";
      description = ''
        The Linux Rex server's Unix socket. null is
        `$XDG_RUNTIME_DIR/rex/server.sock`, a personal server's.
        REX_WINE_SOCKET overrides it for one start.
      '';
    };

    renderer = mkOption {
      type = types.enum ["dxvk" "wined3d"];
      default = "dxvk";
      description = ''
        Direct3D 11 through DXVK (Vulkan), or Wine's own WineD3D (OpenGL),
        which uses about ten times the CPU. REX_WINE_RENDERER overrides it for
        one start.
      '';
    };

    hideMaximized = mkOption {
      type = types.bool;
      default = true;
      description = ''
        Hide the maximized state from the app (with a normaliz.dll proxy), so
        a window the compositor maximizes lays out in its own size instead of
        the whole monitor's. REX_WINE_HIDE_MAXIMIZED=1 or 0 overrides it for
        one start.
      '';
    };

    scale = mkOption {
      type = types.either (types.enum ["auto"]) (types.numbers.between 1 5);
      default = "auto";
      example = 1.5;
      description = ''
        How much larger to draw the app. "auto" uses the scale set in the
        Wayland compositor, or 1 with the X11 driver. Wine has one scale for
        every monitor, so with several it's the highest. It's Wine's DPI; one
        you set yourself, such as in winecfg, wins over "auto". It applies
        when Rex starts with no other Rex window open. REX_WINE_SCALE
        overrides it for one start.
      '';
    };

    bundledFonts = mkOption {
      type = types.bool;
      default = true;
      description = ''
        Make the app's default fonts available to it: Cascadia Mono for
        terminals, and Inter Variable in place of Segoe UI. Without them,
        and without installed fonts named in config.ini, the app draws no
        text. Other installed fonts stay available.
      '';
    };

    disabledWineDrivers = mkOption {
      type = types.listOf types.str;
      default = ["winebth.sys" "winebus.sys" "winehid.sys" "wineusb.sys"];
      example = ["winebth.sys"];
      description = ''
        Wine drivers not to load, by file name. The defaults mirror Bluetooth,
        USB and HID devices into Wine's registry, which the app doesn't need
        (keyboard and mouse come through the display driver). The Bluetooth
        driver grew the registry to hundreds of MB, making the app freeze
        whenever Wine saved it; while it's listed, its devices are also
        removed from the registry. `[]` loads them all.
      '';
    };

    wineDebug = mkOption {
      type = types.str;
      default = "-all";
      example = "+loaddll";
      description = "WINEDEBUG's default. A WINEDEBUG in the environment wins.";
    };

    desktopEntry = {
      enable = mkOption {
        type = types.bool;
        default = true;
        description = "Install a desktop entry for rex-wine.";
      };
      name = mkOption {
        type = types.str;
        default = "Rex (Windows)";
        description = "The desktop entry's name.";
      };
      icon = mkOption {
        type = types.either types.str types.path;
        default = "rex-wine";
        description = ''
          The desktop entry's icon: a name from the icon theme, or a file.
          "rex-wine" is the app's own icon, taken from it when it's built.
        '';
      };
    };

    ssh.disableMultiplexing = mkOption {
      type = types.bool;
      default = true;
      description = ''
        With {option}`programs.ssh.enable`, include
        {option}`programs.rex-wine.ssh.configFile`, before all other blocks,
        in {option}`programs.ssh.includes`. It turns off connection sharing
        (ControlMaster) for ssh started from Wine; shared connections make the
        app's SSH tunnels to `ssh://` hosts exit at once. If you set
        {option}`programs.ssh.includes` with `lib.mkForce`, this include is
        dropped (with a warning): add `ssh.configFile` to your list yourself,
        before any block that sets ControlMaster.
      '';
    };

    ssh.configFile = mkOption {
      type = types.str;
      readOnly = true;
      default = "${cfg.package.sshConfig}";
      defaultText = literalExpression "config.programs.rex-wine.package.sshConfig";
      description = ''
        The ssh config file that
        {option}`programs.rex-wine.ssh.disableMultiplexing` includes,
        for adding to your own {option}`programs.ssh.includes`.
      '';
    };

    dataDir = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = literalExpression ''"''${config.xdg.stateHome}/rex-wine"'';
      description = ''
        The directory for the Wine prefix, logs and state, as an absolute
        path. null is `$XDG_DATA_HOME/rex-wine`.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions =
      [
        {
          assertion = pkgs.stdenv.hostPlatform.system == "x86_64-linux";
          message = "programs.rex-wine is only available on x86_64-linux.";
        }
      ]
      ++ map (name: {
        assertion = cfg.${name} == null || lib.hasPrefix "/" cfg.${name};
        message = "programs.rex-wine.${name} must be an absolute path (~ and $HOME aren't expanded).";
      }) ["dataDir" "appDir"];

    warnings =
      lib.optional (
        cfg.ssh.disableMultiplexing
        && config.programs.ssh.enable
        && !lib.elem cfg.ssh.configFile config.programs.ssh.includes
      ) ''
        programs.rex-wine.ssh.disableMultiplexing is on, but its ssh config
        isn't in programs.ssh.includes: something overrode it, probably
        lib.mkForce. ssh:// hosts fail with "exit status 0" when ssh shares
        connections. Add config.programs.rex-wine.ssh.configFile to your
        programs.ssh.includes, before any block that sets ControlMaster, or
        set programs.rex-wine.ssh.disableMultiplexing = false.
      '';

    programs.rex-wine.finalPackage = cfg.package.override {
      rex-wine-app = app;
      inherit
        (cfg)
        dataDir
        driver
        settings
        extraArgs
        environment
        appDir
        initialConfig
        windowsCommands
        defaultShell
        defaultShellArgs
        socket
        renderer
        hideMaximized
        scale
        bundledFonts
        wineDebug
        disabledWineDrivers
        ;
      desktopEntry = cfg.desktopEntry.enable;
      desktopName = cfg.desktopEntry.name;
      inherit (cfg.desktopEntry) icon;
      palettes =
        lib.mapAttrs (_: p:
          if lib.isAttrs p && !lib.isDerivation p
          then toIni p
          else p)
        cfg.palettes;
    };

    home.packages = [cfg.finalPackage];

    programs.ssh.includes = lib.mkIf cfg.ssh.disableMultiplexing (lib.mkBefore [cfg.ssh.configFile]);
  };
}
