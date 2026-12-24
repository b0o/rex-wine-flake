# The Vulkan layer rex-bench loads into the measured app to log its frames
# (see presentlog.c).
{
  lib,
  stdenv,
  vulkan-headers,
}:
stdenv.mkDerivation {
  pname = "rex-wine-bench-layer";
  version = "1";
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [./presentlog.c ./presentlog.json];
  };
  buildInputs = [vulkan-headers];
  buildPhase = ''
    runHook preBuild
    $CC -O2 -Wall -Wextra -Werror -shared -fPIC -pthread -o libpresentlog.so presentlog.c
    runHook postBuild
  '';
  installPhase = ''
    runHook preInstall
    install -Dm755 libpresentlog.so -t $out/share/vulkan/explicit_layer.d
    install -Dm644 presentlog.json -t $out/share/vulkan/explicit_layer.d
    runHook postInstall
  '';
  meta = {
    description = "A Vulkan layer that logs present times and frame hashes for rex-bench";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
