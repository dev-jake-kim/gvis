# gvis

Live horizontal-bar view of GPU utilization, VRAM and the processes using each GPU — a `watch -n 1 nvidia-smi` replacement.

```
 gvis · every 0.5s · 13:24:59 · Ctrl+C to quit
───────────────────────────────────────────────────────────────────────────────────────
 GPU 0 NVIDIA GeForce RTX 4090(user:jinsu pid:1018369, user:jinsu pid:1018370)
   UTIL ████████████████████████████████████████████████████████████               100%
   VRAM ██████████████████████████████▍░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ 12.2/24.0 GiB  51%

 GPU 1 NVIDIA GeForce RTX 4090
   UTIL ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░                 0%
   VRAM ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  0.0/24.0 GiB   0%
```

## Install

```sh
uv tool install -e .
```

## Usage

```sh
gvis          # refresh every 1s
gvis 0.5      # refresh every 0.5s (minimum 0.1)
```

Bars are green < 50%, yellow < 80%, red ≥ 80%.

Each GPU line lists its compute processes as `user:<name> pid:<pid>`; the list is cut with `…` when it
exceeds the terminal width. `user:?` means the pid is not visible in this host's `/proc`
(e.g. it belongs to another PID namespace). Requires the NVIDIA driver (NVML, `libnvidia-ml.so`).
