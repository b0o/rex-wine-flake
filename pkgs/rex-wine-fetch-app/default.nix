{
  lib,
  writeShellApplication,
  coreutils,
  curl,
  openssl,
  rex-wine-app,
  flakeRef ? "github:b0o/rex-wine-flake",
}:
writeShellApplication {
  name = "rex-wine-fetch-app";
  runtimeInputs = [coreutils curl openssl];
  text = ''
    PINNED_BUILD=${toString rex-wine-app.sources.build}
    PINNED_HASH=${lib.escapeShellArg rex-wine-app.sources.hash}
    FLAKE_REF=${lib.escapeShellArg flakeRef}
    ${builtins.readFile ./fetch-app.sh}
  '';
  meta = {
    description = "Adds a Rex for Windows build to the Nix store for rex-wine";
    license = lib.licenses.mit;
    mainProgram = "rex-wine-fetch-app";
  };
}
