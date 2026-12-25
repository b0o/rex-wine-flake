# Wine patches

These patches modify Wine and are therefore licensed under the GNU Lesser
General Public License, version 2.1 or (at your option) any later version,
like Wine itself (see <https://gitlab.winehq.org/wine/wine/-/blob/master/COPYING.LIB>).
The rest of this repository is MIT-licensed (see `LICENSE` at the top).

- `wine-wayland-monitors.patch`: monitor positions with one mode per output,
  rotated outputs, and maximized/fullscreen window placement
  (`dlls/win32u/sysparams.c`, `dlls/winewayland.drv/{waylanddrv.h,wayland_output.c,window.c}`).
- `wine-wayland-modifiers.patch`: modifiers reported without key events, and
  AltGr characters only where AltGr changes the key
  (`dlls/winewayland.drv/wayland_keyboard.c`).
- `wine-wayland-touchpad.patch`: smooth scrolling, as from touchpads
  (`dlls/winewayland.drv/{waylanddrv.h,wayland_pointer.c}`). Based on Etaash
  Mathamsetty's patch in
  [Proton-GE](https://github.com/GloriousEggroll/proton-ge-custom).
- `wine-dwrite-subpixel.patch`: even letter spacing (`dlls/dwrite`).

Keep them to `win32u.so`, `winewayland.so` and `dwrite`: the package
rebuilds only those, and a patch touching `include/`, the server protocol or
`ntdll` would need a full Wine build.
