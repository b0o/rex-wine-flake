# rex-bench: measures the CPU use, frames and key-to-screen latency of Rex for
# Windows under this flake (see README.md and rex_bench.py).
{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
  bashInteractive,
  less,
  wtype,
  grim,
  vulkan-tools,
  rex-wine-bench-layer,
  # This flake, pinned, for building the scratch launcher.
  pinnedFlake,
}:
stdenvNoCC.mkDerivation {
  pname = "rex-wine-bench";
  version = "1";
  src = ./rex_bench.py;
  dontUnpack = true;
  nativeBuildInputs = [makeWrapper];
  installPhase = ''
    runHook preInstall
    install -Dm644 $src $out/libexec/rex-bench/rex_bench.py
    # The panes run bash and less from PATH (the private server's). wtype,
    # grim and vulkaninfo are fallbacks after the user's own.
    makeWrapper ${lib.getExe python3} $out/bin/rex-bench \
      --add-flags $out/libexec/rex-bench/rex_bench.py \
      --set REX_BENCH_LAYER ${rex-wine-bench-layer}/share/vulkan/explicit_layer.d \
      --set-default REX_BENCH_FLAKE ${lib.escapeShellArg pinnedFlake} \
      --prefix PATH : ${lib.makeBinPath [bashInteractive less]} \
      --suffix PATH : ${lib.makeBinPath [wtype grim vulkan-tools]}
    runHook postInstall
  '';
  meta = {
    description = "Measures Rex for Windows' CPU use, frames and latency under rex-wine";
    license = lib.licenses.mit;
    platforms = ["x86_64-linux"];
    mainProgram = "rex-bench";
  };
}
