# Wine Staging (WoW64) with fixes to its Wayland driver, rebuilding only
# the libraries they change.
#
# wine-wayland-monitors.patch fixes three things that broke maximized and
# fullscreen windows with several monitors:
# - win32u put every monitor at 0,0 when the host reports one mode per output
#   (as niri does), since it took the position from the mode list;
# - the Wayland driver ignored rotated outputs' transform, so they overlapped
#   their neighbours;
# - it left maximized and fullscreen windows at their old Win32 position, so
#   their content was drawn offset from the window.
#
# wine-wayland-modifiers.patch makes the Wayland driver press Shift, Ctrl and
# Alt when the compositor reports them held without a key event. A virtual
# keyboard such as wtype reports them only that way, so Rex saw its
# Ctrl+Shift+V as a plain V. It also stops Ctrl+Alt+key typing the key's plain
# character: Wine reads Ctrl+Alt as AltGr, and gave every key an AltGr
# character even where AltGr changes nothing (all of a US layout), so Rex took
# Ctrl+Alt+J and Ctrl+Alt+K as text and not as shortcuts.
#
# wine-wayland-touchpad.patch makes touchpads scroll: the Wayland driver only
# knew a mouse wheel's steps, and ignored their smooth scrolling.
#
# The patches only change win32u.so, winewayland.so and dwrite, so instead of
# rebuilding all of Wine, build just those from the same source and
# settings, and put them in a copy of the binary-cached Wine. Wine finds its
# libraries next to its own programs, so the copy (not symlinks) uses them.
# A patch to anything other modules share (include/, the server protocol,
# ntdll) needs the full build instead.
#
# Tested with the Wine 11 development series; nixpkgs' stable Wine 11.0
# predates some of the fixes the app relies on.
{
  lib,
  runCommand,
  pkgsCross,
  inter,
  wineWow64Packages,
  wineBase ? wineWow64Packages.staging,
}: let
  wineLibs = [
    "dlls/win32u/win32u.so"
    "dlls/winewayland.drv/winewayland.so"
    "dlls/dwrite/dwrite.so"
  ];
  wineDlls = ["x86_64-windows" "i386-windows"];
  patchedLibs = wineBase.overrideAttrs (old: {
    pname = "${old.pname}-patched-libs";
    patches =
      (old.patches or [])
      ++ [
        ./patches/wine-wayland-monitors.patch
        ./patches/wine-wayland-modifiers.patch
        ./patches/wine-wayland-touchpad.patch
        ./patches/wine-dwrite-subpixel.patch
      ];
    buildFlags = wineLibs ++ map (arch: "dlls/dwrite/${arch}/dwrite.dll") wineDlls;
    installPhase = ''
      runHook preInstall
      install -Dm755 -t $out/lib/wine/x86_64-unix ${lib.escapeShellArgs wineLibs}
      for arch in ${lib.escapeShellArgs wineDlls}; do
        install -Dm755 -t $out/lib/wine/$arch dlls/dwrite/$arch/dwrite.dll
      done
      runHook postInstall
    '';
    postInstall = "";
  });
  subpixelTest = pkgsCross.mingw-msvcrt-x86_64.stdenv.mkDerivation {
    name = "dwrite-subpixel-test";
    src = ./subpixel-test.c;
    dontUnpack = true;
    buildPhase = "$CC -O2 -Wall -Werror -o subpixel-test.exe $src -ldwrite -lshell32";
    installPhase = "install -Dm755 -t $out/bin subpixel-test.exe";
  };
  testSubpixel = wine:
    runCommand "wine-dwrite-subpixel-check" {} ''
      export HOME=$TMPDIR WINEPREFIX=$TMPDIR/prefix WINEDEBUG=-all
      export WINEDLLOVERRIDES="mscoree=;mshtml=;winemenubuilder.exe=d"
      ${wine}/bin/wine ${subpixelTest}/bin/subpixel-test.exe \
        'Z:${inter}/share/fonts/truetype/InterVariable.ttf' | tee result
      ${wine}/bin/wineserver -k || true
      cp result $out
    '';
  patched =
    runCommand wineBase.name {
      inherit (wineBase) meta;
      passthru =
        wineBase.passthru
        // {
          inherit patchedLibs wineBase testSubpixel;
          tests.subpixel = testSubpixel patched;
        };
    } ''
      cp -r ${wineBase} $out
      chmod -R u+w $out
      cp -r ${patchedLibs}/lib/wine/. $out/lib/wine/
    '';
in
  patched
