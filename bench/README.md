# rex-bench

`rex-bench` measures how Rex for Windows performs under this flake: the
app's CPU use, its frames, and how long a key takes to show up on screen. It
compares configurations (`config.ini` settings) on your machine, so that
settings advice isn't based on one setup only.

Results so far are in [results/](results/), and the README's
[Performance](../README.md#performance) section sums them up.

## What it measures, and why

- **CPU:** the app process's CPU time over 15 s, in % of one core. Under
  Wine the app redraws whole frames, so this is where settings would show
  up first.
- **Frames:** a small Vulkan layer ([layer/presentlog.c](layer/presentlog.c))
  logs the time of every present: frames per second and the gaps between
  frames (median, 95th and 99th percentile, longest).
- **Latency (first change):** the time from a key to the first presented
  frame that shows it. The layer copies a region of every frame (the top of
  the typing pane) and logs a hash of it, so a new hash is the first frame
  with the key's effect. Keys go through `rex send`, which includes starting
  the `rex` command, and with `--keyboard` through the real keyboard path
  (wtype, which includes wtype itself). It covers the server, the bridge,
  Wine, the app and DXVK, but not the compositor or the display. Hashing
  costs the app CPU, so latency is measured in separate starts of the app.

Two things it doesn't measure:

- **Frame rate isn't responsiveness.** The app draws only when something
  changes; with animations off it draws fewer frames by design, and under
  heavy output the frame rate varied between runs of the same
  configuration. Look at latency and frame times, not fps.
- **Settle time.** Animations, the cursor trail and smooth scrolling don't
  delay the first frame that shows a change, but the motion after it takes
  longer, which can make typing *feel* slower. rex-bench doesn't measure
  when the screen stops moving; say how it feels in your report.

GPU load, mouse scrolling and resizing aren't measured either.

## Scenarios and configurations

The app runs fullscreen with four panes (`main`, `right`, `below`,
`corner`). `rex-bench --help` lists the scenarios:

| Scenario | Workload | Latency probes |
| --- | --- | --- |
| `idle` | nothing | typing in `main` |
| `typing` | 10 characters/s into `main` | |
| `agent` | an agent-like stream (words in bursts, a status line at 10 Hz) | typing |
| `build` | a build log (500 long colored lines/s, half the time) | typing |
| `busy` | agent, build log and `less +F` on a growing file at once | typing |
| `pager` | `less -S` on a big file in `main` | `j` and space |
| `flood` | one pane printing unique lines as fast as it can | |
| `pagers` | `less +F` in all four panes, each file growing by 200 lines/s | |

Configurations are presets (`baseline`, `vsync-on`, `cursor-blink-off`,
`animations-off`, `smooth-scrolling-off`, `cursor-trail-off`, `opaque`,
`blur-off`, `tiled-off`, `effects-off`) or your own `NAME=FILE`, where FILE
has `config.ini` lines applied on top of the baseline (the app's defaults
with `win32.vsync = false`, as rex-wine seeds). Each configuration runs
`--reps` times (default 2), in opposite orders.

## Requirements

- This flake's app in the Nix store (as for `nix run`), and `rex` on `PATH`
  (your Linux Rex server's command).
- A Wayland session. niri is best supported: rex-bench fullscreens the
  window and checks focus through niri's IPC. On other compositors it asks
  you to fullscreen the window at every start, and `--keyboard` is refused.
- About 7 minutes per configuration and run with every scenario; the
  default (two configurations, two runs) takes about half an hour.

## Running it

```sh
nix run github:b0o/rex-wine-flake#bench -- --help
# The defaults: baseline and vsync-on, every scenario, two runs.
nix run github:b0o/rex-wine-flake#bench
# Your own settings against the baseline, with real keys too.
nix run github:b0o/rex-wine-flake#bench -- baseline mine=my-settings.ini --keyboard
```

It writes `results.json` and `results.md` to a new `rex-bench-<date>/`
folder (`--out`). The summary includes the system information it can find:
GPU and driver, CPU, distribution, compositor and output mode, Rex for
Windows build, Wine and DXVK versions, and the flake.

If latency probes miss (`missed` in the results), the hashed region may not
cover the typing pane's first lines: check with `--screenshot` and give
`--rect x,y,w,h` (swapchain pixels).

## Safety

- **It uses your screen.** The app opens fullscreen on the focused output
  and restarts several times. Don't use the computer while it runs.
- **`--keyboard` types real keys** with wtype. Before every key it checks
  through niri that the focused window is the scratch app's, and stops the
  keyboard probes otherwise. Step away anyway.
- **It doesn't touch your own Rex.** A private Rex server, the scratch
  launcher and every `rex` command run with `HOME`, `XDG_*` and
  `XDG_RUNTIME_DIR` in the scratch directory (`~/.cache/rex-bench`), and
  the scratch launcher keeps its Wine prefix and app folder there. Only
  processes with that `WINEPREFIX` are stopped. It never uses the
  clipboard.
- `--screenshot` saves a screenshot of the output with grim, for checking
  the layout; keep it to yourself.
- If it's interrupted, `rex-bench --cleanup` stops a scratch app or server
  left running.

## Submitting results

Results from other GPUs, compositors and resolutions are welcome, and so
are reports of how it feels:

- open a
  [performance report](https://github.com/b0o/rex-wine-flake/issues/new?template=performance.yml)
  with `results.md` attached or pasted, or
- open a pull request adding `results/<date>-<gpu>-<compositor>-<resolution>.md`
  (and optionally the JSON), like the existing ones.

Check the files first: they shouldn't contain anything private (they list
store paths and versions, not your files).
