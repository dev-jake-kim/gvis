"""gvis: live horizontal-bar view of GPU utilization, VRAM and GPU processes, refreshed like `watch -n`."""

from __future__ import annotations

import argparse
import os
import pwd
import shutil
import sys
import time
from dataclasses import dataclass

import pynvml

PARTIALS = " ▏▎▍▌▋▊▉"  # 1/8-cell steps for sub-character bar precision
MiB = 1024 * 1024

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[90m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
RED = "\x1b[31m"

LABEL = "   {:<4} "  # "   UTIL " / "   VRAM "
LABEL_W = 8
MIN_BAR_W = 10
MAX_BAR_W = 60  # keep numbers close to the bar on wide terminals


@dataclass(frozen=True, slots=True)
class GpuProc:
    user: str
    pid: int


@dataclass(frozen=True, slots=True)
class GpuSample:
    index: int
    name: str
    util: float | None  # percent
    mem_used: float | None  # MiB
    mem_total: float | None  # MiB
    procs: tuple[GpuProc, ...] = ()


def proc_user(pid: int) -> str:
    try:
        uid = os.stat(f"/proc/{pid}").st_uid
    except OSError:  # already exited, or a pid from another PID namespace (container)
        return "?"
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _nvml(fn, *args):
    try:
        return fn(*args)
    except pynvml.NVMLError:  # e.g. NotSupported on some boards
        return None


def sample(index: int, handle, name: str) -> GpuSample:
    util = _nvml(pynvml.nvmlDeviceGetUtilizationRates, handle)
    # v2 excludes driver-reserved memory, matching nvidia-smi's "memory.used".
    mem = _nvml(pynvml.nvmlDeviceGetMemoryInfo, handle, pynvml.nvmlMemory_v2)
    pids = sorted({p.pid for p in _nvml(pynvml.nvmlDeviceGetComputeRunningProcesses, handle) or ()})
    return GpuSample(
        index,
        name,
        util.gpu if util else None,
        mem.used / MiB if mem else None,
        mem.total / MiB if mem else None,
        tuple(GpuProc(proc_user(pid), pid) for pid in pids),
    )


def _color(frac: float) -> str:
    if frac < 0.5:
        return GREEN
    if frac < 0.8:
        return YELLOW
    return RED


def bar(frac: float, width: int) -> str:
    frac = min(max(frac, 0.0), 1.0)
    full, rem = divmod(round(frac * width * 8), 8)
    filled = "█" * full + (PARTIALS[rem] if rem else "")
    return f"{_color(frac)}{filled}{DIM}{'░' * (width - len(filled))}{RESET}"


def _row(label: str, frac: float | None, value: str, value_w: int, width: int) -> str:
    bar_w = min(MAX_BAR_W, max(MIN_BAR_W, width - LABEL_W - value_w - 2))
    body = bar(frac, bar_w) if frac is not None else f"{DIM}{'·' * bar_w}{RESET}"
    return f"{LABEL.format(label)}{body} {value.rjust(value_w)}"


def _title(s: GpuSample, width: int) -> str:
    title = f" {BOLD}GPU {s.index}{RESET} {DIM}{s.name}{RESET}"
    if not s.procs:
        return title
    procs = "(" + ", ".join(f"user:{p.user} pid:{p.pid}" for p in s.procs) + ")"
    room = width - len(f" GPU {s.index} {s.name}")
    if len(procs) > room:  # many processes: cut instead of wrapping the line
        procs = procs[: max(room - 1, 0)] + "…"
    return title + procs


def render(samples: list[GpuSample], interval: float, width: int) -> list[str]:
    clock = time.strftime("%H:%M:%S")
    rows = []
    for s in samples:
        util_txt = f"{s.util:3.0f}%" if s.util is not None else "N/A"
        if s.mem_used is not None and s.mem_total:
            mem_frac = s.mem_used / s.mem_total
            mem_txt = f"{s.mem_used / 1024:4.1f}/{s.mem_total / 1024:.1f} GiB {mem_frac * 100:3.0f}%"
        else:
            mem_frac, mem_txt = None, "N/A"
        util_frac = s.util / 100 if s.util is not None else None
        rows.append((s, util_frac, util_txt, mem_frac, mem_txt))

    # One shared value column so every bar across all GPUs has the same length.
    value_w = max(max(len(r[2]), len(r[4])) for r in rows)
    lines = [
        f" {BOLD}gvis{RESET} {DIM}· every {interval:g}s · {clock} · Ctrl+C to quit{RESET}",
        f"{DIM}{'─' * min(width, LABEL_W + MAX_BAR_W + 1 + value_w)}{RESET}",
    ]
    for s, util_frac, util_txt, mem_frac, mem_txt in rows:
        lines.append(_title(s, width))
        lines.append(_row("UTIL", util_frac, util_txt, value_w, width))
        lines.append(_row("VRAM", mem_frac, mem_txt, value_w, width))
        lines.append("")
    return lines


def draw(lines: list[str]) -> None:
    # Home cursor, overwrite each line, clear leftovers: no full-screen clear, so no flicker.
    sys.stdout.write("\x1b[H" + "\x1b[K\n".join(lines) + "\x1b[K\x1b[J")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gvis",
        description="Live horizontal-bar view of GPU utilization, VRAM and GPU processes.",
    )
    parser.add_argument(
        "interval",
        nargs="?",
        type=float,
        default=1.0,
        help="refresh interval in seconds, like `watch -n` (default: 1)",
    )
    args = parser.parse_args(argv)
    if args.interval < 0.1:
        parser.error("interval must be >= 0.1 seconds")

    # One NVML session for the whole run: driver init (~1.6s without persistence mode) is paid once.
    try:
        pynvml.nvmlInit()
        devices = []
        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            devices.append((i, handle, pynvml.nvmlDeviceGetName(handle)))
    except pynvml.NVMLError as e:
        print(f"gvis: NVML unavailable: {e}", file=sys.stderr)
        return 1
    if not devices:
        print("gvis: no NVIDIA GPU found", file=sys.stderr)
        return 1

    sys.stdout.write("\x1b[?1049h\x1b[?25l")  # alternate screen, hide cursor
    try:
        samples: list[GpuSample] = []
        last_size = None
        next_tick = time.monotonic()
        while True:
            now = time.monotonic()
            if now >= next_tick:
                samples = [sample(*d) for d in devices]
                next_tick += args.interval
                if next_tick <= now:  # fell behind (slow terminal / suspend): don't burst
                    next_tick = now + args.interval
                last_size = None  # force redraw
            size = shutil.get_terminal_size()
            if size != last_size:  # new sample, or terminal resized
                draw(render(samples, args.interval, size.columns))
                last_size = size
            time.sleep(max(0.0, min(next_tick - time.monotonic(), 0.2)))
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\x1b[?25h\x1b[?1049l")  # show cursor, leave alternate screen
        sys.stdout.flush()
        pynvml.nvmlShutdown()
    return 0
