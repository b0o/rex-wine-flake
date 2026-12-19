# unix-exec.exe runs the Linux program it is named after (linked into the
# prefix as ssh.exe, the Linux ssh), relaying its input and output through a
# Unix socket and a native helper, and waits for it, since Wine can't give a
# Linux program a Windows program's pipes or the caller a handle to wait on
# (see unix-exec.c).
{
  lib,
  stdenv,
  pkgsCross,
}: let
  helper = stdenv.mkDerivation {
    pname = "rex-unix-exec-helper";
    version = "1";
    src = ./unix-exec-helper.c;
    dontUnpack = true;
    buildPhase = ''
      runHook preBuild
      $CC -O2 -Wall -Werror -o unix-exec-helper $src
      runHook postBuild
    '';
    installPhase = ''
      runHook preInstall
      install -Dm755 -t $out/bin unix-exec-helper
      runHook postInstall
    '';
    meta = {
      description = "Linux half of unix-exec.exe";
      license = lib.licenses.mit;
      platforms = lib.platforms.linux;
    };
  };
in
  pkgsCross.mingw-msvcrt-x86_64.stdenv.mkDerivation {
    pname = "rex-unix-exec";
    version = "1";
    src = ./unix-exec.c;
    dontUnpack = true;
    buildPhase = ''
      runHook preBuild
      $CC -O2 -Wall -Werror -DHELPER='"${helper}/bin/unix-exec-helper"' \
        -o unix-exec.exe $src -lws2_32 -lshell32
      runHook postBuild
    '';
    installPhase = ''
      runHook preInstall
      install -Dm644 unix-exec.exe $out/bin/unix-exec.exe
      runHook postInstall
    '';
    passthru = {inherit helper;};
    meta = {
      description = "Runs a Linux program from Windows programs under Wine, relaying its input and output";
      license = lib.licenses.mit;
      platforms = lib.platforms.windows;
    };
  }
