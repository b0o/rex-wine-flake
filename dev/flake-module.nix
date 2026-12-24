# The dev partition of ../flake.nix: the checks, the dev shell and the
# formatter, with the inputs of ./flake.nix.
{
  inputs,
  self,
  ...
}: {
  perSystem = {
    config,
    system,
    lib,
    pkgs,
    scope,
    ...
  }: let
    # The Python scripts' libraries, for ty and the dev shell.
    python = pkgs.python3.withPackages (ps: [ps.cryptography ps.pefile ps.pillow ps.pytest ps.signify]);

    # Installed as a pre-commit hook by `nix develop`, and run on every file by
    # `nix flake check`. Run them all by hand with `pre-commit run -a`; `nix fmt`
    # runs those that fix files (not the linters with `formatter = false`).
    preCommit = inputs.git-hooks.lib.${system}.run {
      src = ../.;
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

    launcher = config.checks.rex-wine-launcher;

    # A Home Manager configuration with the module and these settings.
    homeManager = modules:
      inputs.home-manager.lib.homeManagerConfiguration {
        inherit pkgs;
        modules =
          [
            self.homeModules.default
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
                package = launcher;
              };
            }
          ]
          ++ modules;
      };

    hm =
      (homeManager [
        {
          programs.rex-wine = {
            defaultShell = "nu";
            defaultShellArgs = ["--login" "a b"];
            dataDir = "/home/test/rex-data";
            socket = "/run/test/rex.sock";
            settings = {
              fallback_fonts = ["A" "B C"];
              # Can't turn the updater back on.
              "updates.check_frequency" = "daily";
            };
            extraArgs = ["--extra"];
            environment.DXVK_HUD = "fps";
            desktopEntry.name = "Rex Test";
            palettes.test = {
              name = "Test";
              colors = ["#000000" "#ffffff"];
            };
          };
        }
      ]).config;
    # programs.ssh.includes forced without the ssh block, then with it. Home
    # Manager prints a configuration's warnings whenever it's read, so the
    # check prints the expected warning once.
    forcedWarnings = (homeManager [{programs.ssh.includes = lib.mkForce ["other"];}]).config.warnings;
    # A relative dataDir fails.
    relativeDataDir =
      (builtins.tryEval
        (homeManager [{programs.rex-wine.dataDir = "~/rex";}]).config.home.packages).success;
    forcedWithFile =
      (homeManager [
        ({config, ...}: {
          programs.ssh.includes = lib.mkForce ["other" config.programs.rex-wine.ssh.configFile];
        })
      ]).config;
  in {
    checks = {
      pre-commit = preCommit;

      home-manager-module = let
        inherit (hm.programs.rex-wine) finalPackage;
      in
        assert lib.assertMsg (hm.warnings == []) "unexpected warnings: ${toString hm.warnings}";
        assert lib.assertMsg (lib.length forcedWarnings == 1) "no warning for a forced programs.ssh.includes";
        assert lib.assertMsg (forcedWithFile.warnings == []) "a warning although ssh.configFile is included";
        assert lib.assertMsg (!relativeDataDir) "a relative dataDir was accepted";
          pkgs.runCommand "home-manager-module-check" {
            launcher = "${finalPackage}/bin/rex-wine";
            wine = scope.wine-wayland-patched;
            sshConfig = hm.home.file.".ssh/config".text;
            forcedSshConfig = forcedWithFile.home.file.".ssh/config".text;
            sshBlock = hm.programs.rex-wine.ssh.configFile;
            passAsFile = ["sshConfig" "forcedSshConfig"];
          } ''
            set -eu
            # The patched Wine, not nixpkgs' own.
            grep -q "$wine/bin" $launcher
            grep -q -- '--config:default_shell=nu' $launcher
            grep -qF -- "'--config:shells.nu.command=nu --login \"a b\"'" $launcher
            grep -qF -- "'--config:fallback_fonts=[A, B C]'" $launcher
            grep -qF -- "'--config:updates.check_frequency=manual'" $launcher
            if grep -qF -- 'check_frequency=daily' $launcher; then exit 1; fi
            grep -qF -- "--extra" $launcher
            grep -qF -- 'export DXVK_HUD=fps' $launcher
            grep -qF -- '/run/test/rex.sock' $launcher
            grep -q '^Name=Rex Test$' ${finalPackage}/share/applications/rex-wine.desktop
            grep -q 'palettes/test.ini' $launcher
            grep -qE "^ *data='?/home/test/rex-data'?$" $launcher
            grep -q 'vsync = false' $(grep -o '/nix/store/[^ ]*-rex-wine-initial-config.ini' $launcher | head -1)
            # The Wine ssh block is included before every other block.
            head -1 $sshConfigPath | grep -qE "^Include $sshBlock( |\$)"
            grep -q 'ControlMaster no' $sshBlock
            # ssh.configFile works in a forced list.
            grep -qE "^Include .* $sshBlock( |\$)" $forcedSshConfigPath
            touch $out
          '';
    };

    devShells.default = pkgs.mkShell {
      inherit (preCommit) shellHook;
      packages = [python] ++ preCommit.enabledPackages;
    };

    # The hooks' formatter takes only files; this also takes directories, as in
    # `nix fmt .`, and formats the tracked files in them.
    formatter = pkgs.writeShellApplication {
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
