{
  description = "Rex for Windows under Wine, backed by the native Linux Rex server";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
    # Only for checking the Home Manager module.
    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = {
    self,
    nixpkgs,
    home-manager,
  }: let
    inherit (nixpkgs) lib;
    system = "x86_64-linux";
    flakeRef = "github:b0o/rex-wine-flake";

    # Rex for Windows is unfree; allow it, and only it, here.
    unfree = ["rexapp.exe" "rex-wine-app" "rex-wine"];
    pkgs = import nixpkgs {
      inherit system;
      config.allowUnfreePredicate = p: lib.elem (lib.getName p) unfree;
    };
    scope = pkgs.callPackage ./pkgs {inherit flakeRef;};

    # Stands in for the app in checks: it isn't downloadable without
    # enrolling, so CI only builds the real one when it has the feed.
    fakeApp = pkgs.runCommand "rex-wine-app-fake" {version = "fake";} ''
      install -D /dev/null $out/libexec/rex-wine/rexapp.exe
    '';
    launcherCheck = scope.rex-wine.override {rex-wine-app = fakeApp;};

    # The Python scripts' libraries, for ty and the dev shell.
    python = pkgs.python3.withPackages (ps: [ps.cryptography ps.pefile ps.signify]);
    pythonSources = lib.fileset.toSource {
      root = ./.;
      fileset = lib.fileset.unions [
        ./pyproject.toml
        (lib.fileset.fileFilter (f: f.hasExt "py") ./.)
      ];
    };
  in {
    packages.${system} = {
      default = scope.rex-wine;
      inherit
        (scope)
        rex-wine
        rex-wine-app
        rex-wine-fetch-app
        rex-wine-update
        wine-wayland-patched
        rex-bridge
        rex-normaliz-proxy
        rex-unix-exec
        ;
    };

    apps.${system} = let
      app = drv: {
        type = "app";
        program = lib.getExe drv;
        meta.description = drv.meta.description;
      };
    in {
      default = app scope.rex-wine;
      fetch-app = app scope.rex-wine-fetch-app;
      update = app scope.rex-wine-update;
    };

    # Users of the overlay need to allow the unfree rexapp.exe, rex-wine-app
    # and rex-wine.
    overlays.default = final: _prev: let
      s = final.callPackage ./pkgs {inherit flakeRef;};
    in {
      rexWinePackages = s;
      inherit (s) rex-wine rex-wine-app rex-wine-fetch-app wine-wayland-patched;
    };

    homeManagerModules = rec {
      rex-wine = import ./modules/home-manager.nix {inherit self;};
      default = rex-wine;
    };

    checks.${system} = {
      inherit
        (scope)
        wine-wayland-patched
        rex-bridge
        rex-normaliz-proxy
        rex-unix-exec
        rex-wine-fetch-app
        rex-wine-update
        ;
      python = pkgs.runCommand "python-check" {nativeBuildInputs = [pkgs.ruff pkgs.ty];} ''
        cd ${pythonSources}
        export HOME=$TMPDIR RUFF_CACHE_DIR=$TMPDIR/ruff
        ruff check --no-cache .
        ruff format --no-cache --check .
        ty check --python ${python} .
        touch $out
      '';

      # The launcher (and its shellcheck) with a stand-in app.
      rex-wine-launcher = launcherCheck;

      home-manager-module = let
        hm = home-manager.lib.homeManagerConfiguration {
          inherit pkgs;
          modules = [
            self.homeManagerModules.default
            {
              home = {
                username = "test";
                homeDirectory = "/home/test";
                stateVersion = "25.11";
              };
              programs.ssh = {
                enable = true;
                enableDefaultConfig = false;
              };
              programs.rex-wine = {
                enable = true;
                package = launcherCheck;
                defaultShell = "nu";
                palettes.test = {
                  name = "Test";
                  colors = ["#000000" "#ffffff"];
                };
              };
            }
          ];
        };
        inherit (hm.config.programs.rex-wine) finalPackage;
        sshConfig = hm.config.home.file.".ssh/config".text;
      in
        pkgs.runCommand "home-manager-module-check" {
          launcher = "${finalPackage}/bin/rex-wine";
          wine = scope.wine-wayland-patched;
          inherit sshConfig;
          passAsFile = ["sshConfig"];
        } ''
          set -eu
          # The patched Wine, not nixpkgs' own.
          grep -q "$wine/bin" $launcher
          grep -q -- '--config:default_shell=nu' $launcher
          grep -q -- '--config:shells.nu.command=nu' $launcher
          grep -q 'palettes/test.ini' $launcher
          grep -q 'vsync = false' $(grep -o '/nix/store/[^ ]*-rex-wine-initial-config.ini' $launcher | head -1)
          # The Wine ssh block is included before every other block.
          head -1 $sshConfigPath | grep -q '^Include /nix/store/.*-rex-wine-ssh_config'
          touch $out
        '';
    };

    devShells.${system}.default = pkgs.mkShell {
      packages = [python pkgs.ruff pkgs.ty pkgs.alejandra];
    };

    formatter.${system} = pkgs.alejandra;
  };
}
