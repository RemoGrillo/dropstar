<p align="center">
  <img src="share/icons/hicolor/scalable/apps/io.github.remogrillo.dropstar.svg" width="112" alt="Dropstar">
</p>

<h1 align="center">Dropstar</h1>

<p align="center">
  A tray app for <a href="https://github.com/antirez/ds4">ds4</a> (DwarfStar), antirez's engine for running large
  language models locally.<br>
  Turn ds4 on and off, pick the model it loads, and see what the machine is doing.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/RemoGrillo/dropstar?color=5ec8ff" alt="License: GPL-3.0"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/GTK-4-4A86CF?logo=gtk&amp;logoColor=white" alt="GTK 4">
  <img src="https://img.shields.io/badge/Linux-Wayland-FCC624?logo=linux&amp;logoColor=black" alt="Linux, Wayland">
  <img src="https://img.shields.io/badge/Arch%20Linux-1793D1?logo=archlinux&amp;logoColor=white" alt="Arch Linux">
  <img src="https://img.shields.io/badge/GPU-AMD%20ROCm-ED1C24?logo=amd&amp;logoColor=white" alt="AMD ROCm">
  <a href="https://github.com/antirez/ds4"><img src="https://img.shields.io/badge/for-ds4%20(DwarfStar)-0b1022" alt="for ds4"></a>
  <a href="https://github.com/RemoGrillo/dropstar/commits/main"><img src="https://img.shields.io/github/last-commit/RemoGrillo/dropstar" alt="Last commit"></a>
</p>

<p align="center">
  <img src="docs/popup-ready.png" width="390" alt="The popup with ds4 ready: Qwen4 35B-A3B loaded, GPU at 93%, ds4 using 25 GiB of GPU memory">
  &nbsp;
  <img src="docs/popup-loading.png" width="390" alt="The popup while ds4 loads the model">
</p>

<p align="center">
  <img src="docs/tray-states.png" width="752" alt="The tray icon: off, loading, ready, generating, error, another ds4 running">
</p>

<p align="center"><sub>Real data, Qwen4 35B-A3B on a Strix Halo laptop (Radeon 8060S, 64 GB), balanced power profile.</sub></p>

The name and the icon come from the Droplet (水滴), the Trisolaran probe of Liu Cixin's *The Dark Forest*: a
mirror-smooth teardrop that falls through the solar system like a star. It also keeps ds4's initials, D·S.

Built for Arch Linux with an AMD GPU and ROCm (Strix Halo in particular), it should work on any Linux desktop with a
StatusNotifierItem tray.

## What it does

- **Tray icon** that shows ds4's state: off (an empty drop), loading (the mirror fills up), ready (a chrome
  droplet), generating (it glows), error (red).
- **Left click**: a popup with ds4's state, an on/off switch, the model picker and live graphs of GPU load and clock,
  GPU memory (how much of it ds4 uses), CPU, RAM and swap, SoC power and battery. It also switches the power
  profile, which on laptops can double ds4's speed.
- **Middle click**: turn ds4 on or off.
- **Right click**: menu with the model, the context size, multi-token prediction, the power profile, the server log,
  the API address and start at login.
- While ds4 works, the popup and the tooltip show what it is doing: reading the prompt (with progress) or
  generating, with the speed in tokens per second.
- The RAM graph carries a threshold for the selected model: the most RAM that may be in use for it to load (its
  weights, prefill buffers, KV cache and ROCm's 2 GiB reserve). Above it the graph turns red and the caption says how
  many GiB are too many; below it, how much room is left.
- Warns when a model needs more GPU memory than the system allows, when there is not enough free RAM to load it
  (on an APU the GPU memory is system RAM), and when another ds4 process is already using the GPU. If ds4 runs out
  of memory anyway, it says so plainly instead of showing ROCm's last log line.

## How it runs ds4

`ds4-server` runs as a transient systemd user unit, `dropstar-ds4.service`, not as a child of the tray:

- the model stays loaded if Dropstar quits or restarts, and Dropstar attaches to it again;
- the server's output goes to the journal: `journalctl --user -u dropstar-ds4 -f` (or *Show the log* in the menu);
- `systemctl --user stop dropstar-ds4` stops it from anywhere.

The API is ds4's own (OpenAI, Anthropic and Responses compatible), at `http://127.0.0.1:8000/v1` by default.

## Requirements

- A built [ds4](https://github.com/antirez/ds4) checkout with at least one model in `gguf/`.
- Python 3.11 or newer, PyGObject, GTK 4, librsvg (`python-gobject gtk4 librsvg` on Arch).
- Optional: `gtk4-layer-shell` to open the popup next to the tray (KDE Plasma, Hyprland, Sway…);
  `power-profiles-daemon` and `upower` for the power profile and the battery.
- GPU figures come from `amdgpu`; with other GPUs the popup shows CPU, RAM and power only.

## Install

From a checkout (changes in the code take effect at the next start):

```sh
git clone https://github.com/RemoGrillo/dropstar ~/Desk/RemoDEV/dropstar
cd ~/Desk/RemoDEV/dropstar
make link          # ~/.local/bin/dropstar, menu entry and icon pointing here
dropstar
```

System-wide: `sudo make install` (`PREFIX=/usr` and `DESTDIR` for packaging).

Then tick *Start at login* in the menu.

## Settings

`~/.config/dropstar/config.toml`, written by the menu; edit it by hand while Dropstar is closed.

| Key | Default | |
|---|---|---|
| `ds4_dir` | found | The ds4 checkout. Otherwise `$DS4_DIR`, `ds4-server` in `$PATH`, or a `ds4` folder up to two levels below the home. |
| `model` | `ds4flash.gguf` | The GGUF to load. |
| `model_dirs` | `[]` | More folders with models. |
| `ctx` | `32768` | Context tokens. |
| `mtp` | `true` | Multi-token prediction (`--mtp`). |
| `host`, `port` | `127.0.0.1`, `8000` | Where the API listens. |
| `extra_args` | `[]` | More `ds4-server` options, e.g. `["--power", "60"]`. |
| `popup_position` | `auto` | `auto` (next to the icon), `top-right`, `bottom-right`, `top-left`, `bottom-left`. |

## Notes

- On an APU the model lives in GTT, the part of system RAM the GPU may map: by default half of the RAM. The popup's
  *GPU memory* graph is that limit. Bigger models or contexts need it raised (`ttm.pages_limit` on the kernel command
  line), see ds4's `STRIXHALO.md`.
- Short on RAM? `extra_args = ["--prefill-chunk", "1024"]` shrinks ds4's prefill buffers from about 6 GiB to 1 GiB
  (Qwen4 35B-A3B: 23.8 GiB planned instead of 28.9), at the cost of slower reading of long prompts.
- On laptops the *balanced* profile may cap the SoC's power (about 20 W on a Lenovo Yoga with Strix Halo, with the GPU
  stuck near 1 GHz): *performance* roughly doubles ds4's speed.
- Dropstar reads `/proc`, `/sys` and D-Bus only: no network, no telemetry. The battery comes from UPower, so Dropstar
  itself never runs ACPI methods.

## License

GPL-3.0-or-later. ds4 is a separate project, under its own license.
