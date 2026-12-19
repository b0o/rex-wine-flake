{
  lib,
  writers,
  python3Packages,
  cacert,
  rex-wine-app,
  flakeRef ? "github:b0o/rex-wine-flake",
  flakeRev ? null,
}:
(writers.writePython3Bin "rex-wine-fetch-app" {
  libraries = [python3Packages.signify];
  makeWrapperArgs =
    [
      "--set"
      "REX_WINE_SOURCES"
      "${rex-wine-app.sourcesFile}"
      "--set"
      "REX_WINE_FLAKE_REF"
      flakeRef
      "--set-default"
      "SSL_CERT_FILE"
      "${cacert}/etc/ssl/certs/ca-bundle.crt"
    ]
    ++ lib.optionals (flakeRev != null) ["--set" "REX_WINE_FLAKE_REV" flakeRev];
  # Linted with ruff and type-checked with ty in the flake's checks.
  doCheck = false;
} (builtins.readFile ./fetch_app.py))
// {
  meta = {
    description = "Adds a Rex for Windows build to the Nix store for rex-wine";
    license = lib.licenses.mit;
    mainProgram = "rex-wine-fetch-app";
  };
}
