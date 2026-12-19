# rex-bridge.exe serves the named pipe Rex for Windows looks for its local
# server on and relays it to the Linux server's Unix socket (see bridge.c).
{
  lib,
  pkgsCross,
}:
pkgsCross.mingw-msvcrt-x86_64.stdenv.mkDerivation {
  pname = "rex-bridge";
  version = "1";
  src = ./bridge.c;
  dontUnpack = true;
  buildPhase = ''
    runHook preBuild
    $CC -O2 -Wall -Werror -o rex-bridge.exe $src -lws2_32 -ladvapi32 -lshell32
    runHook postBuild
  '';
  installPhase = ''
    runHook preInstall
    install -Dm644 rex-bridge.exe $out/bin/rex-bridge.exe
    runHook postInstall
  '';
  meta = {
    description = "Relays Rex for Windows' local-server pipe to a Linux Rex server under Wine";
    license = lib.licenses.mit;
    platforms = lib.platforms.windows;
  };
}
