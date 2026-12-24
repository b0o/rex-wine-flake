# rex-vulkan-check: whether Vulkan finds a GPU (see vulkan-check.c). The
# launcher runs it before the app, which can't draw without one.
{
  lib,
  runCommandCC,
  vulkan-headers,
  vulkan-loader,
}:
runCommandCC "rex-vulkan-check" {
  buildInputs = [vulkan-headers vulkan-loader];
  meta = {
    description = "Checks whether Vulkan finds a GPU";
    license = lib.licenses.mit;
    platforms = ["x86_64-linux"];
    mainProgram = "rex-vulkan-check";
  };
} ''
  mkdir -p $out/bin
  $CC -std=c11 -O2 -Wall -Wextra -Werror ${./vulkan-check.c} -lvulkan -o $out/bin/rex-vulkan-check
''
