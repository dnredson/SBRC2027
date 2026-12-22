"""Shared helpers for FreshBind testbed components.

Node-side modules must run on Python >= 3.6 with the standard library only
(Jetson Nano / JetPack 4 ships Python 3.6; Raspberry Pi OS ships 3.9-3.11).
Avoid dataclasses, walrus, time.time_ns, subprocess.run(capture_output=...).
"""
import glob
import json
import os
import socket
import subprocess
import sys
import threading
import time

PROTOCOL_VERSION = 1


def wall():
    """Wall-clock seconds (synchronised across nodes by NTP/chrony)."""
    return time.time()


def mono():
    return time.monotonic()


# ---------------------------------------------------------------- /proc readers
def parse_cpus(text):
    """'4,5-6' -> [4, 5, 6]; '' -> None (all CPUs)."""
    if not text:
        return None
    out = []
    for part in str(text).split(","):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def read_cpu_times(cpus=None):
    """(total, idle) jiffies, aggregate or over a CPU subset (local multi-node emulation)."""
    total = idle = 0
    with open("/proc/stat") as f:
        for line in f:
            if not line.startswith("cpu"):
                break
            name = line.split(None, 1)[0]
            if cpus is None and name != "cpu":
                continue
            if cpus is not None and (name == "cpu" or int(name[3:]) not in cpus):
                continue
            values = [int(v) for v in line.split()[1:9]]
            total += sum(values)
            idle += values[3] + values[4]  # idle + iowait
    return total, idle


class CpuSampler(object):
    """Utilisation (%) between consecutive calls, from /proc/stat."""

    def __init__(self, cpus=None):
        self.cpus = cpus
        self.prev = read_cpu_times(cpus)

    def sample(self):
        total, idle = read_cpu_times(self.cpus)
        dt, di = total - self.prev[0], idle - self.prev[1]
        self.prev = (total, idle)
        return 100.0 * (dt - di) / dt if dt > 0 else 0.0


def read_per_core_times():
    """{core: (total, idle)} jiffies for every cpuN line of /proc/stat."""
    out = {}
    with open("/proc/stat") as f:
        for line in f:
            if not line.startswith("cpu"):
                break
            name = line.split(None, 1)[0]
            if name == "cpu":
                continue
            values = [int(v) for v in line.split()[1:9]]
            out[int(name[3:])] = (sum(values), values[3] + values[4])
    return out


class PerCoreSampler(object):
    """Per-core utilisation (%) between consecutive calls, from /proc/stat."""

    def __init__(self):
        self.prev = read_per_core_times()

    def sample(self):
        cur = read_per_core_times()
        out = {}
        for c, (t, i) in cur.items():
            pt, pi = self.prev.get(c, (t, i))
            dt, di = t - pt, i - pi
            out[str(c)] = round(100.0 * (dt - di) / dt, 2) if dt > 0 else 0.0
        self.prev = cur
        return out


def read_temperature_c():
    """CPU temperature (C): thermal zone whose type mentions 'cpu' (Pi: cpu-thermal,
    Jetson: CPU-therm), else hwmon k10temp/coretemp (x86), else max over zones."""
    zones = []
    for path in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        try:
            with open(path + "/type") as f:
                kind = f.read().strip()
            with open(path + "/temp") as f:
                zones.append((kind, int(f.read().strip()) / 1000.0))
        except (OSError, ValueError):
            pass
    for kind, value in zones:
        if "cpu" in kind.lower():
            return value
    for path in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        try:
            with open(path + "/name") as f:
                name = f.read().strip()
            if name in ("k10temp", "coretemp", "zenpower"):
                with open(path + "/temp1_input") as f:
                    return int(f.read().strip()) / 1000.0
        except (OSError, ValueError):
            pass
    return max(v for _, v in zones) if zones else None


def read_freq_khz():
    out = []
    for path in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")):
        try:
            with open(path) as f:
                out.append(int(f.read().strip()))
        except (OSError, ValueError):
            pass
    return out


def read_throttled():
    """Raspberry Pi firmware throttling flags (hex string) or None elsewhere."""
    try:
        p = subprocess.Popen(["vcgencmd", "get_throttled"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True)
        out, _ = p.communicate(timeout=2)
        return out.strip().split("=", 1)[1] if "=" in out else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def process_cpu_seconds():
    t = os.times()
    return t[0] + t[1]


# ---------------------------------------------------------------- messaging
def encode(obj):
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def send_request(host, port, obj, timeout=120.0):
    """One request per TCP connection; newline-delimited JSON reply."""
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(encode(obj))
        s.shutdown(socket.SHUT_WR)
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf.decode()) if buf else None


def read_request(conn):
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = conn.recv(65536)
        if not chunk:
            break
        buf += chunk
    return json.loads(buf.decode()) if buf.strip() else None


class JsonlLog(object):
    """Thread-safe JSON-lines log; flushes every `flush_every` records."""

    def __init__(self, path, flush_every=50):
        self.path = path
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.f = open(path, "a")
        self.lock = threading.Lock()
        self.n = 0
        self.flush_every = flush_every

    def write(self, obj):
        line = json.dumps(obj, separators=(",", ":"))
        with self.lock:
            self.f.write(line + "\n")
            self.n += 1
            if self.n % self.flush_every == 0:
                self.f.flush()

    def close(self):
        with self.lock:
            self.f.flush()
            os.fsync(self.f.fileno())
            self.f.close()


def host_info():
    info = dict(hostname=socket.gethostname(), python=sys.version.split()[0], machine=os.uname().machine,
                kernel=os.uname().release, cpus=os.cpu_count())
    try:
        with open("/proc/device-tree/model") as f:
            info["model"] = f.read().strip("\x00\n")
    except OSError:
        try:
            for line in open("/proc/cpuinfo"):
                if line.startswith("model name"):
                    info["model"] = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
    return info


def parse_hostport(text, default_host="127.0.0.1"):
    host, _, port = text.rpartition(":")
    return (host or default_host), int(port)
