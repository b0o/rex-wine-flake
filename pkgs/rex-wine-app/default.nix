# Superlogical's Rex for Windows, unmodified, and its icons.
#
# Rex for Windows is in beta and only available to Rex Discord members, so it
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
  fetchAppCommand ? "nix run github:b0o/rex-wine-flake#fetch-app",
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

        Rex for Windows is in beta and available to everyone in the Rex
        Discord. Log in with Discord on Rex's Installation page to get the
        download link (https://www.superlogical.com/rex/docs/installation),
        then add the app with:

          ${fetchAppCommand}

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
      description = "Superlogical's Rex for Windows client (beta)";
      homepage = "https://www.superlogical.com/rex";
      license = lib.licenses.unfree;
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
      platforms = ["x86_64-linux"];
    };
  }
