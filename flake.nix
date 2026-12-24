{
  description = "Rex for Windows under Wine, backed by the native Linux Rex server";

  # Users of this flake lock only these. The development tools (Home Manager
  # for its check, and the linters) are inputs of ./dev, in its own lock file,
  # and only the checks, the dev shell and the formatter load them.
  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
    flake-parts = {
      url = "github:hercules-ci/flake-parts";
      inputs.nixpkgs-lib.follows = "nixpkgs";
    };
  };

  outputs = inputs @ {
    self,
    nixpkgs,
    flake-parts,
  }: let
    # Commands printed for users run this exact flake, so they pin the same
    # build: this revision, or without one (a dirty tree), this source.
    # Forks should change flakeRef.
    scopeArgs = {
      flakeRef = "github:b0o/rex-wine-flake";
      flakeRev = self.rev or null;
      flakeSource =
        if self ? rev
        then null
        else self.outPath;
    };
  in
    flake-parts.lib.mkFlake {inherit inputs;} {
      imports = [flake-parts.flakeModules.partitions];

      systems = ["x86_64-linux"];

      partitions.dev = {
        extraInputsFlake = ./dev;
        module = ./dev/flake-module.nix;
      };
      partitionedAttrs = {
        checks = "dev";
        devShells = "dev";
        formatter = "dev";
      };

      perSystem = {
        system,
        lib,
        pkgs,
        scope,
        ...
      }: {
        _module.args = {
          # Rex for Windows, and the Linux server its GUI tests use, are
          # unfree; allow them, and only them, here.
          pkgs = import nixpkgs {
            inherit system;
            config.allowUnfreePredicate = p:
              lib.elem (lib.getName p) ["rexapp.exe" "rex-wine-app" "rex-wine" "rex-server"];
          };
          scope = pkgs.callPackage ./pkgs scopeArgs;
        };

        packages = {
          default = scope.rex-wine;
          inherit
            (scope)
            rex-wine
            rex-wine-with-mesa
            rex-wine-app
            rex-wine-fetch-app
            rex-wine-update
            rex-wine-bench
            rex-wine-bench-layer
            rex-wine-gui-test
            wine-wayland-patched
            rex-bridge
            rex-normaliz-proxy
            rex-unix-exec
            rex-vulkan-check
            rex-wayland-scale
            ;
        };

        apps = let
          app = drv: {
            program = lib.getExe drv;
            meta.description = drv.meta.description;
          };
        in {
          default = app scope.rex-wine;
          with-mesa =
            app scope.rex-wine-with-mesa
            // {meta.description = "Rex for Windows, with Mesa's GPU drivers for distros other than NixOS";};
          fetch-app = app scope.rex-wine-fetch-app;
          update = app scope.rex-wine-update;
          bench = app scope.rex-wine-bench;
          gui-test = app scope.rex-wine-gui-test;
        };

        # Everything but the app itself. The dev partition adds the linters
        # and the Home Manager module's check.
        checks = {
          inherit
            (scope)
            wine-wayland-patched
            rex-bridge
            rex-normaliz-proxy
            rex-unix-exec
            rex-vulkan-check
            rex-wayland-scale
            rex-wine-fetch-app
            rex-wine-update
            rex-wine-bench
            ;

          wine-dwrite-subpixel = scope.wine-wayland-patched.tests.subpixel;

          # The launcher (and its shellcheck) with a stand-in app: the app
          # isn't publicly downloadable, so CI only builds the real one when
          # it has the feed.
          rex-wine-launcher = scope.rex-wine.override {
            rex-wine-app = pkgs.runCommand "rex-wine-app-fake" {version = "fake";} ''
              install -D /dev/null $out/libexec/rex-wine/rexapp.exe
            '';
          };

          # Users lock only nixpkgs and flake-parts (see inputs above).
          inputs = let
            lock = lib.importJSON ./flake.lock;
            direct = lib.attrNames lock.nodes.${lock.root}.inputs;
            all = lib.attrNames (lib.removeAttrs lock.nodes [lock.root]);
          in
            assert lib.assertMsg (direct == ["flake-parts" "nixpkgs"] && all == direct)
            "flake.lock locks more than nixpkgs and flake-parts: ${toString all}";
              pkgs.emptyFile;
        };
      };

      flake = {
        # Users of the overlay need to allow the unfree rexapp.exe,
        # rex-wine-app and rex-wine.
        overlays.default = final: _prev: let
          s = final.callPackage ./pkgs scopeArgs;
        in {
          rexWinePackages = s;
          inherit (s) rex-wine rex-wine-app rex-wine-fetch-app wine-wayland-patched;
        };

        homeModules = rec {
          rex-wine = import ./modules/home-manager.nix {inherit self;};
          default = rex-wine;
        };
        # The older name.
        homeManagerModules = self.homeModules;
      };
    };
}
