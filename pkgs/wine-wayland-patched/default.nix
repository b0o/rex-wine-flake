# Wine Staging (WoW64) with fixes to its Wayland driver, rebuilding only
# the two libraries they change.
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
# The patches only change win32u.so and winewayland.so, so instead of
# rebuilding all of Wine, build just those two from the same source and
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
  wineWow64Packages,
  wineBase ? wineWow64Packages.staging,
}: let
  wineLibs = [
    "dlls/win32u/win32u.so"
    "dlls/winewayland.drv/winewayland.so"
  ];
  patchedLibs = wineBase.overrideAttrs (old: {
    pname = "${old.pname}-patched-libs";
    patches =
      (old.patches or [])
      ++ [
        ./patches/wine-wayland-monitors.patch
        ./patches/wine-wayland-modifiers.patch
        ./patches/wine-wayland-touchpad.patch
      ];
    buildFlags = wineLibs;
    installPhase = ''
      runHook preInstall
      install -Dm755 -t $out/lib/wine/x86_64-unix ${lib.escapeShellArgs wineLibs}
      runHook postInstall
    '';
    postInstall = "";
  });
in
  runCommand wineBase.name {
    inherit (wineBase) meta;
    passthru = wineBase.passthru // {inherit patchedLibs wineBase;};
  } ''
    cp -r ${wineBase} $out
    chmod -R u+w $out
    cp ${patchedLibs}/lib/wine/x86_64-unix/*.so $out/lib/wine/x86_64-unix/
  ''
