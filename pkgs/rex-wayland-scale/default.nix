# rex-wayland-scale: prints the highest monitor scale set in the Wayland
# compositor (see wayland-scale.c), for the launcher to give Wine as its DPI.
{
  lib,
  runCommandCC,
  wayland,
  wayland-protocols,
  wayland-scanner,
}:
runCommandCC "rex-wayland-scale" {
  nativeBuildInputs = [wayland-scanner];
  buildInputs = [wayland];
  meta = {
    description = "Prints the highest monitor scale set in the Wayland compositor";
    license = lib.licenses.mit;
    platforms = ["x86_64-linux"];
    mainProgram = "rex-wayland-scale";
  };
} ''
  xml=${wayland-protocols}/share/wayland-protocols/unstable/xdg-output/xdg-output-unstable-v1.xml
  wayland-scanner client-header $xml xdg-output-unstable-v1.h
  wayland-scanner private-code $xml xdg-output-unstable-v1.c
  mkdir -p $out/bin
  $CC -std=c11 -O2 -Wall -Wextra -Werror -I. ${./wayland-scale.c} xdg-output-unstable-v1.c \
    -lwayland-client -o $out/bin/rex-wayland-scale
''
