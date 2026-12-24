# rex-gui-test: runs the real Rex for Windows under rex-wine in a headless
# compositor and tests its GUI (see README.md).
{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
  bashInteractive,
  coreutils,
  grim,
  libxkbcommon,
  mesa,
  ncurses,
  sway-unwrapped,
  wl-clipboard,
  rex-server,
  rex-wine,
  rex-wine-with-mesa,
}: let
  python = python3.withPackages (ps: [ps.pillow ps.pytest]);
in
  stdenvNoCC.mkDerivation {
    pname = "rex-wine-gui-test";
    version = "1";
    src = lib.fileset.toSource {
      root = ./.;
      fileset = lib.fileset.fileFilter (f: f.hasExt "py") ./.;
    };
    nativeBuildInputs = [makeWrapper];
    installPhase = ''
      runHook preInstall
      mkdir -p $out/libexec/rex-gui-test
      cp *.py $out/libexec/rex-gui-test/
      # Only this PATH, not the user's: a program the launcher needs but doesn't
      # bring along then fails here, not on someone's machine.
      makeWrapper ${lib.getExe python} $out/bin/rex-gui-test \
        --add-flags "-B -m pytest -p no:cacheprovider --rootdir $out/libexec/rex-gui-test $out/libexec/rex-gui-test" \
        --set REX_GUI_LAUNCHER ${lib.getExe rex-wine} \
        --set REX_GUI_LAUNCHER_MESA ${lib.getExe rex-wine-with-mesa} \
        --set REX_GUI_VERSION ${lib.escapeShellArg rex-wine.app.sources.fullVersion} \
        --set REX_GUI_FORCED ${../../pkgs/rex-wine/forced-settings.json} \
        --set REX_GUI_VULKAN ${mesa}/share/vulkan/icd.d/lvp_icd.x86_64.json \
        --set PATH ${lib.makeBinPath [
        bashInteractive
        coreutils
        grim
        libxkbcommon
        ncurses
        sway-unwrapped
        wl-clipboard
        rex-server
      ]}
      runHook postInstall
    '';
    meta = {
      description = "Tests Rex for Windows' GUI under rex-wine in a headless compositor";
      license = lib.licenses.mit;
      platforms = ["x86_64-linux"];
      mainProgram = "rex-gui-test";
    };
  }
