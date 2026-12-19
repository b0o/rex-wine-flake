{
  description = "Rex for Windows under Wine, backed by the native Linux Rex server";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
    # Only for checking the Home Manager module.
    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # Linters and formatters, as pre-commit hooks and a flake check.
    git-hooks = {
      url = "github:cachix/git-hooks.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = {
    self,
    nixpkgs,
    home-manager,
    git-hooks,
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

    # Installed as a pre-commit hook by `nix develop`, and run on every file by
    # `nix flake check`. Run them all by hand with `pre-commit run -a`; `nix fmt`
    # runs those that fix files (not the linters with `formatter = false`).
    preCommit = git-hooks.lib.${system}.run {
      src = ./.;
      hooks = {
        # Nix
        alejandra.enable = true;
        statix = {
          enable = true;
          formatter = false;
        };
        deadnix = {
          enable = true;
          formatter = false;
        };

        # Python (settings in pyproject.toml)
        ruff.enable = true;
        ruff-format.enable = true;
        ty = {
          enable = true;
          formatter = false;
          settings.python = "${python}";
        };

        # C (settings in .clang-format)
        clang-format = {
          enable = true;
          types_or = lib.mkForce ["c"];
        };

        # Markdown (settings in .rumdl.toml)
        rumdl = {
          enable = true;
          package = pkgs.rumdl;
          entry = "${pkgs.rumdl}/bin/rumdl check --fix";
        };

        # GitHub Actions
        actionlint.enable = true;
        zizmor.enable = true;

        # Every file. Patches keep their whitespace: it's part of the diff.
        check-added-large-files.enable = true;
        check-merge-conflicts.enable = true;
        check-json.enable = true;
        check-toml.enable = true;
        check-yaml.enable = true;
        end-of-file-fixer = {
          enable = true;
          excludes = ["\\.patch$"];
        };
        trim-trailing-whitespace = {
          enable = true;
          excludes = ["\\.patch$"];
        };
      };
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
      pre-commit = preCommit;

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
      inherit (preCommit) shellHook;
      packages = [python] ++ preCommit.enabledPackages;
    };

    # The hooks' formatter takes only files; this also takes directories, as in
    # `nix fmt .`, and formats the tracked files in them.
    formatter.${system} = pkgs.writeShellApplication {
      name = "rex-wine-fmt";
      runtimeInputs = [pkgs.git];
      text = ''
        fmt=${lib.getExe preCommit.config.formatter}
        if [ "$#" -eq 0 ]; then exec "$fmt"; fi
        mapfile -t files < <(git ls-files --full-name -- "$@")
        if [ "''${#files[@]}" -eq 0 ]; then exit 0; fi
        cd "$(git rev-parse --show-toplevel)"
        exec "$fmt" "''${files[@]}"
      '';
    };
  };
}
