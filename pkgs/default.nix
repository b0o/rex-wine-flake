# The flake's packages, as a scope over any nixpkgs.
{
  lib,
  newScope,
  flakeRef ? "github:b0o/rex-wine-flake",
}:
lib.makeScope newScope (self: {
  inherit flakeRef;
  wine-wayland-patched = self.callPackage ./wine-wayland-patched {};
  rex-bridge = self.callPackage ./rex-bridge {};
  rex-normaliz-proxy = self.callPackage ./rex-normaliz-proxy {};
  rex-unix-exec = self.callPackage ./rex-unix-exec {};
  rex-wine-app = self.callPackage ./rex-wine-app {};
  rex-wine-fetch-app = self.callPackage ./rex-wine-fetch-app {};
  rex-wine = self.callPackage ./rex-wine {};
  rex-wine-update = self.callPackage ../scripts {};
})
