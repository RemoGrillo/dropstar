"""ds4-server run as a transient systemd user unit, dropstar-ds4.service.

A unit instead of a child process: the model stays loaded when Dropstar quits or restarts (it attaches to the running
unit again), its output goes to the journal, and `systemctl --user stop dropstar-ds4` works from anywhere.
Dropstar follows the unit's journal to know when the server listens and how fast it is generating.
"""
import collections
import os
import re
import threading
import time
import urllib.request

from gi.repository import Gio, GLib

UNIT = "dropstar-ds4.service"

RE_LISTEN = re.compile(r"listening on (http://\S+)")
RE_DECODE = re.compile(r"decoding chunk=([\d.]+) t/s avg=([\d.]+) t/s")
RE_PREFILL = re.compile(r"chunk (\d+)/(\d+) \(([\d.]+)%\) chunk=[\d.]+ t/s avg=([\d.]+) t/s")
RE_FINISH = re.compile(r" finish=(\S+)")
RE_OOM = re.compile(r"out of memory|allocation refused|oom-kill|cannot allocate", re.I)
RE_ERROR = re.compile(r"error|fail|cannot|can't|unable|out of memory|not enough|abort|fatal|denied|no such", re.I)
IDLE_AFTER = 5          # seconds without generation lines: the request is over


def run(argv, callback=None):
    """Runs a command without blocking; callback(ok, output)."""
    try:
        proc = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
    except GLib.Error as e:
        if callback:
            callback(False, e.message)
        return

    def done(p, res):
        try:
            _ok, out, _err = p.communicate_utf8_finish(res)
        except GLib.Error as e:
            out = e.message
        if callback:
            callback(p.get_successful(), out or "")

    proc.communicate_utf8_async(None, None, done)


def option(argv, *names, default=None):
    for i, a in enumerate(argv or []):
        if a in names and i + 1 < len(argv):
            return argv[i + 1]
    return default


class Server:
    def __init__(self, on_event):
        self.on_event = on_event          # on_event(kind): "changed", "ready", "failed", "start-failed"
        self.active = "inactive"          # the unit's ActiveState
        self.pid = None
        self.argv = None                  # command line of the running server
        self.cwd = None
        self.ready = False
        self.starting = False             # systemd-run in flight
        self.stopping = False
        self.then = None                  # what to do once stopped (restart)
        self.started = None               # monotonic time of our start, to tell the loading time
        self.since = None                 # wall-clock time the unit became active
        self.load_seconds = None
        self.phase = None                 # "prefill", "decode" or None
        self.speed = None                 # tokens/s right now
        self.avg = None
        self.prefill = None               # (percent, tokens/s)
        self.last_speed = None            # average decode speed of the last reply
        self.last_activity = 0.0
        self.error = None
        self.out_of_memory = False
        self.tail = collections.deque(maxlen=60)
        self.checking = False
        self.polling = False
        self.polled = False
        self.journal = None
        self.follow()
        self.poll()

    # ---- state ----
    @property
    def state(self):
        if self.stopping or self.active == "deactivating":
            return "stopping"
        if self.active == "failed" or (self.error and self.active == "inactive"):
            return "error"
        if self.active in ("active", "activating", "reloading"):
            if not self.ready:
                return "loading"
            if self.phase and time.monotonic() - self.last_activity < IDLE_AFTER:
                return self.phase
            return "ready"
        return "loading" if self.starting else "off"

    @property
    def running(self):
        return self.state not in ("off", "error")

    @property
    def url(self):
        host = option(self.argv, "--host", default="127.0.0.1")
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        return f"http://{host}:{option(self.argv, '--port', default='8000')}/v1"

    def model_path(self):
        m = option(self.argv, "-m", "--model", default="ds4flash.gguf" if self.argv else None)
        if m and not os.path.isabs(m) and self.cwd:
            m = os.path.join(self.cwd, m)
        return os.path.realpath(m) if m else None

    # ---- control ----
    def start(self, argv, cwd, description):
        self.error, self.ready, self.starting, self.phase = None, False, True, None
        self.out_of_memory = False
        self.started, self.load_seconds, self.last_speed = time.monotonic(), None, None
        self.argv, self.cwd = argv, cwd
        self.on_event("changed")
        cmd = ["systemd-run", "--user", "--quiet", "--unit", UNIT, "--description", description,
               "-p", f"WorkingDirectory={cwd}", "-p", "TimeoutStopSec=20", "--", *argv]
        run(["systemctl", "--user", "reset-failed", UNIT], lambda ok, out: run(cmd, self._started))

    def _started(self, ok, out):
        self.starting = False
        if not ok:
            self.error = out.strip().splitlines()[-1] if out.strip() else "systemd-run failed"
            self.on_event("start-failed")
        self.poll()

    def stop(self, then=None):
        if self.active in ("inactive", "failed") and not self.starting:
            self.error = None
            self.on_event("changed")
            run(["systemctl", "--user", "reset-failed", UNIT], lambda ok, out: (self.poll(), then and then()))
            return
        self.stopping, self.then = True, then
        self.on_event("changed")
        run(["systemctl", "--user", "stop", UNIT], self._stopped)

    def _stopped(self, ok, out):
        self.stopping, self.ready, self.phase, self.error = False, False, None, None
        run(["systemctl", "--user", "reset-failed", UNIT])
        then, self.then = self.then, None
        self.poll()
        if then:
            then()

    def restart(self, argv, cwd, description):
        self.stop(then=lambda: self.start(argv, cwd, description))

    # ---- polling ----
    def poll(self):
        if self.polling:
            return
        self.polling = True
        run(["systemctl", "--user", "show", UNIT, "-p", "ActiveState,MainPID,ActiveEnterTimestamp"], self._polled)

    def _polled(self, ok, out):
        self.polling = False
        props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        old = (self.active, self.pid, self.ready)
        first, self.polled = not self.polled, True
        self.active = props.get("ActiveState", "inactive")
        pid = int(props.get("MainPID", "0") or 0) or None
        if pid and pid != self.pid:
            self._attach(pid, props.get("ActiveEnterTimestamp", ""))
        self.pid = pid
        if self.active in ("active", "activating") and not self.ready:
            self.check_ready()
        if self.active not in ("active", "activating", "reloading"):
            self.ready, self.phase = False, None
            if self.active == "failed" and old[0] != "failed" and not self.stopping and not first:
                self.report_failure()
        if old != (self.active, self.pid, self.ready):
            self.on_event("changed")

    def _attach(self, pid, since):
        """Reads the command line of the running server, also when Dropstar did not start it this session."""
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                self.argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
            self.cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            pass
        self.since = since or None

    def check_ready(self):
        """The server is ready when its API answers (the journal may have been missed when attaching)."""
        if self.checking or not self.argv:
            return
        self.checking = True
        url = self.url + "/models"

        def work():
            try:
                with urllib.request.urlopen(url, timeout=1.5) as r:
                    ok = r.status == 200
            except Exception:
                ok = False
            GLib.idle_add(self._checked, ok)

        threading.Thread(target=work, daemon=True).start()

    def _checked(self, ok):
        self.checking = False
        if ok and not self.ready and self.active in ("active", "activating"):
            self._became_ready()
        return False

    def _became_ready(self):
        self.ready = True
        if self.started:
            self.load_seconds = round(time.monotonic() - self.started)
            self.started = None
            self.on_event("ready")
        self.on_event("changed")

    def report_failure(self):
        """The last error line of the server, from the journal."""
        def done(ok, out):
            lines = [l for l in (out.splitlines() if ok else self.tail) if l.strip()]
            own = [l for l in lines if not l.startswith((UNIT, "Started ", "Starting ", "Stopped ", "Stopping "))]
            exits = [l.split(": ", 1)[-1] for l in lines if l.startswith(UNIT) and "process exited" in l]
            errors = [l for l in own if RE_ERROR.search(l)]
            text = (errors or exits or own or ["ds4-server exited"])[-1]
            self.error = re.sub(r"^\d{4} \d\d:\d\d:\d\d ", "", text.strip())[:240]
            self.out_of_memory = any(RE_OOM.search(l) for l in lines)
            self.on_event("failed")
            self.on_event("changed")
        run(["journalctl", "--user", "-u", UNIT, "-n", "40", "-o", "cat", "--no-pager"], done)

    # ---- journal ----
    def follow(self):
        try:
            self.journal = Gio.Subprocess.new(["journalctl", "--user", "-u", UNIT, "-f", "-n", "0", "-o", "cat"],
                                              Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        stream = Gio.DataInputStream.new(self.journal.get_stdout_pipe())
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._read, stream)

    def _read(self, stream, res, _data):
        try:
            line, _length = stream.read_line_finish_utf8(res)
        except GLib.Error:
            line = None
        if line is None:                                   # journalctl ended: follow again in a while
            GLib.timeout_add_seconds(5, lambda: self.follow() and False)
            return
        self.line(line)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._read, stream)

    def line(self, line):
        self.tail.append(line)
        now = time.monotonic()
        m = RE_DECODE.search(line)
        if m:
            self.phase, self.speed, self.avg, self.last_activity = "decode", float(m[1]), float(m[2]), now
            self.on_event("changed")
            return
        m = RE_PREFILL.search(line)
        if m:
            self.phase, self.prefill, self.last_activity = "prefill", (float(m[3]), float(m[4])), now
            self.on_event("changed")
            return
        if RE_FINISH.search(line):
            if self.phase == "decode" and self.avg:
                self.last_speed = self.avg
            self.phase, self.speed, self.avg = None, None, None
            self.on_event("changed")
            return
        if RE_LISTEN.search(line) and not self.ready:
            self._became_ready()
