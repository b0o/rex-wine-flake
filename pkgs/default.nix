# The flake's packages, as a scope over any nixpkgs.
{
  lib,
  newScope,
  flakeRef ? "github:b0o/rex-wine-flake",
  # The flake's revision, if known, so that commands printed for users run the
  # same revision (and so pin the same build).
  flakeRev ? null,
}:
lib.makeScope newScope (self: {
  inherit flakeRef flakeRev;
  wine-wayland-patched = self.callPackage ./wine-wayland-patched {};
  rex-bridge = self.callPackage ./rex-bridge {};
  rex-normaliz-proxy = self.callPackage ./rex-normaliz-proxy {};
  rex-unix-exec = self.callPackage ./rex-unix-exec {};
  rex-wine-app = self.callPackage ./rex-wine-app {};
  rex-wine-fetch-app = self.callPackage ./rex-wine-fetch-app {};
  rex-wine = self.callPackage ./rex-wine {};
  rex-wine-update = self.callPackage ../scripts {};
})
