{
  lib,
  writeShellApplication,
  binutils-unwrapped,
  coreutils,
  curl,
  gawk,
  git,
  gnugrep,
  gnused,
  jq,
  openssl,
  xmlstarlet,
}:
writeShellApplication {
  name = "rex-wine-update";
  runtimeInputs = [binutils-unwrapped coreutils curl gawk git gnugrep gnused jq openssl xmlstarlet];
  text = builtins.readFile ./update.sh;
  meta = {
    description = "Pins a new Rex for Windows build for rex-wine";
    license = lib.licenses.mit;
    mainProgram = "rex-wine-update";
  };
}
