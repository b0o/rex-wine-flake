# The flake's packages, as a scope over any nixpkgs.
{
  lib,
  newScope,
  # The flake, for commands printed for users. Forks should change it in
  # flake.nix.
  flakeRef ? "github:b0o/rex-wine-flake",
  # The flake's revision, if known (a clean checkout).
  flakeRev ? null,
  # The flake's source, for when there's no revision (e.g. a dirty checkout).
  flakeSource ? null,
}:
lib.makeScope newScope (self: {
  inherit flakeRef flakeRev;
  # This exact flake, as a flake reference.
  pinnedFlake =
    if flakeRev != null
    then "${flakeRef}/${flakeRev}"
    else if flakeSource != null
    then "path:${flakeSource}"
    else flakeRef;
  # Runs fetch-app from this exact flake, so it adds the build it pins.
  fetchAppCommand = "nix run ${self.pinnedFlake}#fetch-app";
  wine-wayland-patched = self.callPackage ./wine-wayland-patched {};
  rex-bridge = self.callPackage ./rex-bridge {};
  rex-normaliz-proxy = self.callPackage ./rex-normaliz-proxy {};
  rex-unix-exec = self.callPackage ./rex-unix-exec {};
  rex-vulkan-check = self.callPackage ./rex-vulkan-check {};
  rex-wayland-scale = self.callPackage ./rex-wayland-scale {};
  rex-wine-app = self.callPackage ./rex-wine-app {};
  rex-wine-fetch-app = self.callPackage ./rex-wine-fetch-app {};
  rex-wine = self.callPackage ./rex-wine {};
  rex-wine-with-mesa = self.rex-wine.override {bundledMesa = true;};
  rex-wine-update = self.callPackage ../scripts {};
  rex-wine-bench-layer = self.callPackage ../bench/layer {};
  rex-wine-bench = self.callPackage ../bench {};
  rex-server = self.callPackage ./rex-server {};
  rex-wine-gui-test = self.callPackage ../tests/gui {};
})
