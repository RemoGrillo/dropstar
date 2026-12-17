"""System resources from /proc and /sys, without extra dependencies.

The GPU figures come from amdgpu (the backend ds4 uses on Linux with ROCm): busy %, VRAM and GTT (the system RAM the
GPU may map, which is where an APU like Strix Halo keeps the model), temperature, power and clock from its hwmon.
Battery and power profile are not read here: UPower and power-profiles-daemon are asked over D-Bus (power.py), so
Dropstar never runs ACPI methods itself.
"""
import glob
import os
import time

CLK_TCK = os.sysconf("SC_CLK_TCK")
NCPU = os.cpu_count() or 1


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _int(path):
    v = _read(path)
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def find_hwmon(*names):
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        if _read(os.path.join(h, "name")) in names:
            return h
    return None


def find_amdgpu():
    """(device dir, hwmon dir) of the AMD GPU with the largest GTT, or (None, None)."""
    best = None
    for dev in sorted(glob.glob("/sys/class/drm/card*/device")):
        if "-" in os.path.basename(os.path.dirname(dev)):          # connectors: card1-DP-1, card1-eDP-1…
            continue
        if _read(os.path.join(dev, "vendor")) != "0x1002" or not os.path.exists(os.path.join(dev, "gpu_busy_percent")):
            continue
        hw = sorted(glob.glob(os.path.join(dev, "hwmon", "hwmon*")))
        gtt = _int(os.path.join(dev, "mem_info_gtt_total")) or 0
        if best is None or gtt > best[0]:
            best = (gtt, dev, hw[0] if hw else None)
    return (best[1], best[2]) if best else (None, None)


def gpu_memory_of(pid):
    """Bytes of GPU memory (GTT + VRAM) resident for a process, from the DRM fdinfo of its render nodes."""
    total, clients = 0, set()
    try:
        fds = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return None
    for fd in fds:
        try:
            if not os.readlink(f"/proc/{pid}/fd/{fd}").startswith("/dev/dri/"):
                continue
            with open(f"/proc/{pid}/fdinfo/{fd}") as f:
                info = dict(line.split(":", 1) for line in f if ":" in line)
        except OSError:
            continue
        client = info.get("drm-client-id", "").strip()
        if not client or client in clients:
            continue
        clients.add(client)
        for key in ("drm-resident-gtt", "drm-resident-vram"):
            parts = info.get(key, "").split()
            if parts:
                total += int(parts[0]) * {"KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3}.get(parts[-1], 1)
    return total


class Sampler:
    def __init__(self):
        self.gpu_dev, self.gpu_hwmon = find_amdgpu()
        self.cpu_hwmon = find_hwmon("k10temp", "coretemp", "zenpower")
        self.prev_cpu = None
        self.prev_proc = None

    def sample(self, pid=None):
        s = {"time": time.monotonic()}
        # CPU: share of non-idle jiffies since the previous sample
        with open("/proc/stat") as f:
            vals = [int(x) for x in f.readline().split()[1:9]]
        idle, total = vals[3] + vals[4], sum(vals)
        if self.prev_cpu and total > self.prev_cpu[0]:
            s["cpu"] = 100.0 * (1 - (idle - self.prev_cpu[1]) / (total - self.prev_cpu[0]))
        self.prev_cpu = (total, idle)
        if self.cpu_hwmon:
            t = _int(os.path.join(self.cpu_hwmon, "temp1_input"))
            s["cpu_temp"] = t / 1000 if t is not None else None
        # memory
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0]) * 1024
        s["mem_total"] = mem.get("MemTotal", 0)
        s["mem_avail"] = mem.get("MemAvailable", 0)
        s["mem_used"] = s["mem_total"] - s["mem_avail"]
        s["swap_total"] = mem.get("SwapTotal", 0)
        s["swap_used"] = s["swap_total"] - mem.get("SwapFree", 0)
        # GPU
        if self.gpu_dev:
            d = self.gpu_dev
            s["gpu"] = _int(os.path.join(d, "gpu_busy_percent"))
            for key in ("vram_used", "vram_total", "gtt_used", "gtt_total"):
                s[key] = _int(os.path.join(d, "mem_info_" + key))
            if self.gpu_hwmon:
                h = self.gpu_hwmon
                t = _int(os.path.join(h, "temp1_input"))
                p = _int(os.path.join(h, "power1_average"))
                if p is None:
                    p = _int(os.path.join(h, "power1_input"))
                f = _int(os.path.join(h, "freq1_input"))
                s["gpu_temp"] = t / 1000 if t is not None else None
                s["gpu_power"] = p / 1e6 if p is not None else None
                s["gpu_clock"] = f / 1e6 if f is not None else None        # MHz
        # the ds4 process
        if pid:
            s.update(self.process(pid, s["time"]))
        else:
            self.prev_proc = None
        return s

    def process(self, pid, now):
        out = {}
        status = _read(f"/proc/{pid}/status") or ""
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                out["proc_rss"] = int(line.split()[1]) * 1024
        stat = _read(f"/proc/{pid}/stat")
        if stat:
            fields = stat.rsplit(")", 1)[1].split()
            ticks = int(fields[11]) + int(fields[12])                 # utime + stime
            if self.prev_proc and self.prev_proc[0] == pid and now > self.prev_proc[2]:
                out["proc_cpu"] = 100.0 * (ticks - self.prev_proc[1]) / CLK_TCK / (now - self.prev_proc[2]) / NCPU
            self.prev_proc = (pid, ticks, now)
        out["proc_gpu_mem"] = gpu_memory_of(pid)
        return out


DS4_PROGRAMS = ("ds4-server", "ds4", "ds4-agent", "ds4-bench", "ds4-eval")


def ds4_processes(exclude=()):
    """[(pid, program)] of the ds4 programs running on the system, except the given pids."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in exclude:
            continue
        comm = _read(f"/proc/{name}/comm")
        if comm not in DS4_PROGRAMS:
            continue
        try:
            exe = os.path.basename(os.readlink(f"/proc/{name}/exe")).removesuffix(" (deleted)")   # rebuilt binary
        except OSError:
            continue
        if exe == comm:
            found.append((int(name), comm))
    return found
