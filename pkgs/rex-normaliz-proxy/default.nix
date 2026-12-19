# A normaliz.dll that stands in for the one Rex for Windows imports and hides
# the maximized state from it, so a compositor-maximized window lays out in
# its own size (see unmaximize.c).
{
  lib,
  pkgsCross,
}:
pkgsCross.mingw-msvcrt-x86_64.stdenv.mkDerivation {
  pname = "rex-normaliz-proxy";
  version = "1";
  src = ./unmaximize.c;
  dontUnpack = true;
  buildPhase = ''
    runHook preBuild
    printf 'EXPORTS\nIdnToAscii=shim_IdnToAscii\nIdnToUnicode=shim_IdnToUnicode\n' >normaliz.def
    $CC -O2 -Wall -Werror -shared -o normaliz.dll $src normaliz.def -luser32
    runHook postBuild
  '';
  installPhase = ''
    runHook preInstall
    install -Dm644 normaliz.dll $out/lib/normaliz.dll
    runHook postInstall
  '';
  meta = {
    description = "normaliz.dll proxy that hides the maximized state from Rex for Windows";
    license = lib.licenses.mit;
    platforms = lib.platforms.windows;
  };
}
