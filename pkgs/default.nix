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
  # Runs fetch-app from this exact flake, so it adds the build it pins.
  fetchAppCommand = "nix run ${
    if flakeRev != null
    then "${flakeRef}/${flakeRev}"
    else if flakeSource != null
    then "path:${flakeSource}"
    else flakeRef
  }#fetch-app";
  wine-wayland-patched = self.callPackage ./wine-wayland-patched {};
  rex-bridge = self.callPackage ./rex-bridge {};
  rex-normaliz-proxy = self.callPackage ./rex-normaliz-proxy {};
  rex-unix-exec = self.callPackage ./rex-unix-exec {};
  rex-wine-app = self.callPackage ./rex-wine-app {};
  rex-wine-fetch-app = self.callPackage ./rex-wine-fetch-app {};
  rex-wine = self.callPackage ./rex-wine {};
  rex-wine-update = self.callPackage ../scripts {};
})
