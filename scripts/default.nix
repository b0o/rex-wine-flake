{
  lib,
  writers,
  python3Packages,
  cacert,
  git,
}:
(writers.writePython3Bin "rex-wine-update" {
  libraries = [python3Packages.cryptography python3Packages.pefile];
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [git])
    "--set-default"
    "SSL_CERT_FILE"
    "${cacert}/etc/ssl/certs/ca-bundle.crt"
  ];
  # Linted with ruff and type-checked with ty in the flake's checks.
  doCheck = false;
} (builtins.readFile ./update.py))
// {
  meta = {
    description = "Pins a new Rex for Windows build for rex-wine";
    license = lib.licenses.mit;
    mainProgram = "rex-wine-update";
  };
}
