# Superlogical's Rex for Windows, unmodified, and its icons.
#
# Rex for Windows is in alpha and only available to enrolled testers, so it
# isn't downloaded here: the pinned build (sources.json) must already be in
# the Nix store, where `rex-wine-fetch-app` puts it. `hash` and `version`
# select another build added the same way.
{
  lib,
  stdenvNoCC,
  requireFile,
  icoutils,
  hash ? null,
  version ? null,
  flakeRef ? "github:b0o/rex-wine-flake",
  flakeRev ? null,
}: let
  sources = lib.importJSON ./sources.json;
  pinned = hash == null;
in
  stdenvNoCC.mkDerivation {
    pname = "rex-wine-app";
    version =
      if version != null
      then version
      else if pinned
      then "${sources.version}-${toString sources.build}"
      else "unpinned";

    src = requireFile {
      name = "rexapp.exe";
      hash =
        if pinned
        then sources.hash
        else hash;
      message = ''
        Rex for Windows ${lib.optionalString pinned "build ${toString sources.build} "}isn't in the Nix store yet.

        Rex for Windows is in alpha and available to testers who enroll (see
        the Rex Discord). Download it from Superlogical, then add it with:

          nix run ${flakeRef}${lib.optionalString (flakeRev != null) "/${flakeRev}"}#fetch-app

        If it has saved the app's update feed, it downloads the pinned build
        from it; otherwise it asks for the download link or the downloaded file.
      '';
    };
    dontUnpack = true;

    nativeBuildInputs = [icoutils];

    installPhase = ''
      runHook preInstall

      # A stable file name: Wine names the window class after it.
      install -Dm755 $src $out/libexec/rex-wine/rexapp.exe

      wrestool -x -t 14 -n APPICON $src > rex.ico
      icotool -x rex.ico
      for png in rex_*_*x*x32.png; do
        size=$(echo "$png" | sed -E 's/.*_([0-9]+)x[0-9]+x32\.png/\1/')
        install -Dm644 "$png" $out/share/icons/hicolor/''${size}x''${size}/apps/rex-wine.png
      done

      runHook postInstall
    '';

    passthru = {
      inherit sources pinned;
      sourcesFile = ./sources.json;
    };

    meta = {
      description = "Superlogical's Rex for Windows client (alpha)";
      homepage = "https://www.superlogical.com/rex";
      license = lib.licenses.unfree;
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
      platforms = ["x86_64-linux"];
    };
  }
