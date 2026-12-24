# Superlogical's Linux Rex server, for the GUI tests only: rex-wine uses the
# server you already run. From the public package repository
# (https://www.superlogical.com/rex/docs/linux/installation).
{
  lib,
  stdenv,
  fetchurl,
  autoPatchelfHook,
  zstd,
}:
stdenv.mkDerivation {
  pname = "rex-server";
  version = "1.1.0-preview.4";

  src = fetchurl {
    url = "https://pkgs.superlogical.com/rex/arch/preview/x86_64/rex-1.1.0preview4-1-x86_64.pkg.tar.zst";
    hash = "sha256-Wk5iN2W/KtT2KtURVEHgdlVgz331MuY4lZD9F8IZDlk=";
  };
  sourceRoot = ".";
  unpackCmd = "tar --zstd -xf $curSrc usr/bin";

  nativeBuildInputs = [autoPatchelfHook zstd];
  buildInputs = [stdenv.cc.cc.lib];
  dontStrip = true;

  installPhase = ''
    runHook preInstall
    mkdir -p $out
    cp -r usr/bin $out/bin
    runHook postInstall
  '';

  meta = {
    description = "Superlogical's Rex server for Linux";
    homepage = "https://www.superlogical.com/rex";
    license = lib.licenses.unfree;
    sourceProvenance = [lib.sourceTypes.binaryNativeCode];
    platforms = ["x86_64-linux"];
    mainProgram = "rex";
  };
}
