"""The application: ties the tray, the ds4 server, the resource sampler and the popup together."""
import collections
import os
import shlex
import shutil
import signal
import sys
import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from . import APP_ID, __version__, config, models, power, server, sni, stats
from .i18n import _

HISTORY = 120
GIB = 1024 ** 3
CTX_CHOICES = (8192, 16384, 32768, 65536, 131072)
AUTOSTART = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "autostart",
                         APP_ID + ".desktop")
TERMINALS = (("xdg-terminal-exec", []), ("ghostty", ["-e"]), ("konsole", ["-e"]), ("kitty", []), ("foot", []),
             ("alacritty", ["-e"]), ("wezterm", ["start", "--"]), ("gnome-terminal", ["--"]), ("xterm", ["-e"]))


def ctx_label(n):
    return f"{n // 1024}K"


def duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    return f"{seconds // 3600} h {seconds % 3600 // 60:02d} min"


class App(Gtk.Application):
    def __init__(self, background=False):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.background = background
        self.activated = False

    # ---- startup ----
    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()                                       # live in the tray, without windows
        self.conf = config.load()
        self.ds4_dir = config.find_ds4_dir(self.conf.get("ds4_dir", ""))
        self.rescan()
        self.sampler = stats.Sampler()
        self.history = collections.deque(maxlen=HISTORY)
        self.others = []
        self.popup = None
        self.notifier = power.Notifier("Dropstar", APP_ID)
        self.profiles = power.PowerProfiles(self.refresh)
        self.battery = power.Battery(self.refresh)
        self.server = server.Server(self.server_event)
        self.tray = sni.Tray(self.get_dbus_connection(), self)
        self.ticks = 0
        self.scan_others()
        self.refresh()
        GLib.timeout_add(1000, self.tick)
        if os.environ.get("DROPSTAR_DEBUG"):
            # gdbus call --session --dest io.github.remogrillo.dropstar --object-path /io/github/remogrillo/dropstar
            #   --method org.gtk.Actions.Activate snapshot "[<'/tmp/popup.png'>]" {}
            action = Gio.SimpleAction.new("snapshot", GLib.VariantType("s"))
            action.connect("activate", lambda _a, path: self.ensure_popup().save_png(path.unpack()))
            self.add_action(action)
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *a: self.quit() or False)

    def do_activate(self):
        first, self.activated = not self.activated, True
        if first and self.background:
            return
        self.toggle_popup()                               # launching Dropstar again opens or closes the popup

    def rescan(self):
        self.models = models.scan(self.ds4_dir, self.conf.get("model_dirs", []))

    # ---- what ds4 should run ----
    def selected_model(self):
        path = self.conf.get("model")
        if path:
            real = os.path.realpath(os.path.expanduser(path))
            for m in self.models:
                if m.path == real:
                    return m
            if os.path.isfile(real):
                return models.Model(real, models.pretty(os.path.basename(real)), os.path.getsize(real), None)
        return models.default_model(self.ds4_dir, self.models)

    def running_model(self):
        path = self.server.model_path() if self.server.running else None
        if not path:
            return None
        for m in self.models:
            if m.path == path:
                return m
        return models.Model(path, models.pretty(os.path.basename(path)), 0, None)

    def current_model(self):
        return self.running_model() or self.selected_model()

    def argv_for(self, model):
        c = self.conf
        argv = [os.path.join(self.ds4_dir, "ds4-server"), "-m", model.path, "--ctx", str(int(c["ctx"])),
                "--host", str(c["host"]), "--port", str(int(c["port"]))]
        if c.get("mtp"):
            argv.append("--mtp")
        return argv + [str(a) for a in c.get("extra_args", [])]

    def api_url(self):
        host = str(self.conf.get("host", "127.0.0.1"))
        return f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{self.conf.get('port', 8000)}/v1"

    def pending_restart(self):
        """The running server differs from the settings (another context, MTP, model chosen while stopping…)."""
        m = self.selected_model()
        if not (self.server.running and self.server.argv and m and self.ds4_dir):
            return False
        wanted = self.argv_for(m)[1:]          # the options only: argv[0] may be spelled differently
        return self.server.argv[-len(wanted):] != wanted

    def gpu_limit(self):
        s = self.history[-1] if self.history else self.sampler.sample()
        return s.get("gtt_total")

    def too_big(self, model):
        limit = self.gpu_limit()
        return bool(model and model.resident and limit and model.resident * GIB > limit * 0.97)

    def memory_need(self, model):
        """GiB of free RAM ds4 needs to load the model: resident weights + prefill buffers + KV cache + the 2 GiB ROCm
        leaves to the system. On an APU the GPU memory is system RAM. Buffers and KV follow what ds4 printed for
        Qwen4 35B-A3B: 5.98 GiB of buffers for an 8192-token prefill chunk, 0.22 GiB of KV per 8K of context."""
        if not (model and model.resident):
            return None
        ctx = int(self.conf.get("ctx", 32768))
        chunk = int(server.option([str(a) for a in self.conf.get("extra_args", [])], "--prefill-chunk", default=8192))
        return model.resident + 6.0 * min(chunk, ctx, 8192) / 8192 + 0.22 * ctx / 8192 + 2

    def memory_short(self, model):
        """GiB of RAM missing to load the model, or 0 (only before starting)."""
        need = self.memory_need(model)
        if not need or self.server.running:
            return 0
        s = self.history[-1] if self.history else self.sampler.sample()
        avail = s.get("mem_avail", 0) / GIB
        return need - avail if avail and avail < need else 0

    def ram_threshold(self):
        """(bytes, GiB needed, model name): the most RAM that may be in use for the selected model to load, or None.
        Nothing to check while ds4 runs the selected model as configured; while it runs something else (a change
        waiting for the restart) the GPU memory it holds will be freed, so it counts as available."""
        m = self.selected_model()
        need = self.memory_need(m)
        s = self.history[-1] if self.history else None
        if not need or not s or not s.get("mem_total"):
            return None
        held = 0
        if self.server.running:
            if not self.pending_restart():
                return None
            held = s.get("proc_gpu_mem") or 0
        return s["mem_total"] - need * GIB + held, need, m.name

    def model_label(self, m):
        # what decides whether it fits is the memory it keeps in the GPU, not the file (Qwen's n-grams stay on disk)
        label = f"{m.name}  ·  " + (f"{m.resident:.0f} GiB" if m.resident else f"{m.size / GIB:.0f} GiB")
        if self.too_big(m):
            label += "  ⚠"
        return label

    # ---- actions ----
    def turn_on(self):
        if not self.ds4_dir:
            self.notifier.send("error", _("Could not start ds4"),
                               _("ds4-server was not found. Choose the ds4 folder from the tray menu."), urgent=True)
            return self.refresh()
        m = self.selected_model()
        if not m:
            self.notifier.send("error", _("Could not start ds4"), _("No model selected"), urgent=True)
            return self.refresh()
        self.sample()
        if self.memory_short(m):
            self.notifier.send("memory", _("Little free memory"), self.memory_text(m))
        self.server.start(self.argv_for(m), self.ds4_dir, f"ds4-server (Dropstar): {m.name}")

    def memory_text(self, m):
        s = self.history[-1] if self.history else {}
        return _("{name} needs about {need} of free RAM, {free} are free: close some programs or it may run out of "
                 "memory.", name=m.name, need=f"{self.memory_need(m):.0f} GiB", free=f"{s.get('mem_avail', 0) / GIB:.0f} GiB")

    def turn_off(self):
        self.server.stop()

    def toggle_server(self):
        self.turn_off() if self.server.running else self.turn_on()

    def apply_changes(self):
        m = self.selected_model()
        if m and self.ds4_dir:
            self.server.restart(self.argv_for(m), self.ds4_dir, f"ds4-server (Dropstar): {m.name}")

    def choose_model(self, path):
        self.set_conf("model", path)
        if self.server.running and self.pending_restart():
            self.apply_changes()

    def set_conf(self, key, value):
        if self.conf.get(key) != value:
            self.conf[key] = value
            config.save(self.conf)
        self.refresh()

    def stop_other(self, pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        GLib.timeout_add(1500, lambda: self.scan_others() and False)

    def show_log(self):
        cmd = ["journalctl", "--user", "-u", server.UNIT, "-f", "-n", "300", "-o", "cat"]
        for term, prefix in [(os.environ.get("TERMINAL", ""), ["-e"])] + list(TERMINALS):
            if term and shutil.which(term):
                Gio.Subprocess.new([term, *prefix, *cmd], Gio.SubprocessFlags.NONE)
                return

    def copy_api(self):
        url = self.server.url if self.server.running else self.api_url()
        if shutil.which("wl-copy"):
            Gio.Subprocess.new(["wl-copy", url], Gio.SubprocessFlags.NONE)
        elif self.popup:
            self.popup.get_clipboard().set(url)

    def open_models_folder(self):
        folder = os.path.join(self.ds4_dir, "gguf") if self.ds4_dir else None
        if folder and os.path.isdir(folder):
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(folder).get_uri(), None)

    def choose_ds4_dir(self):
        dialog = Gtk.FileDialog(title=_("Choose the ds4 folder…"))

        def done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return
            path = folder.get_path() if folder else None
            if path and config.find_ds4_dir(path):
                self.ds4_dir = config.find_ds4_dir(path)
                self.set_conf("ds4_dir", self.ds4_dir)
                self.rescan()
                self.refresh()

        dialog.select_folder(None, None, done)

    def autostart(self):
        return os.path.exists(AUTOSTART)

    def set_autostart(self, on):
        if not on:
            if os.path.exists(AUTOSTART):
                os.remove(AUTOSTART)
            return
        exe = shutil.which("dropstar") or os.path.realpath(sys.argv[0])
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        with open(AUTOSTART, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Dropstar\nComment=ds4 in the tray\n"
                    f"Exec={shlex.quote(exe)} --background\nIcon={APP_ID}\nTerminal=false\n"
                    "X-GNOME-Autostart-enabled=true\nX-KDE-autostart-phase=2\n")

    def ensure_popup(self):
        if self.popup is None:
            from .popup import Popup
            self.popup = Popup(self)
        return self.popup

    def toggle_popup(self, x=0, y=0):
        self.sample()
        self.ensure_popup().toggle(x, y)

    # ---- server events ----
    def server_event(self, kind):
        if kind == "ready":
            m = self.running_model()
            self.notifier.send("state", _("ds4 is ready"),
                               _("{model}, loaded in {seconds} s. API: {url}", model=m.name if m else "?",
                                 seconds=self.server.load_seconds, url=self.server.url))
        elif kind in ("failed", "start-failed"):
            body = self.server.error or ""
            if self.server.out_of_memory:
                body = _("Out of memory: ds4 was stopped. Close some programs or lower the context, then turn it on "
                         "again.")
            self.notifier.send("state", _("ds4 stopped with an error") if kind == "failed" else _("Could not start ds4"),
                               body, urgent=True)
        self.refresh()

    # ---- periodic work ----
    def tick(self):
        self.ticks += 1
        visible = bool(self.popup and self.popup.get_visible())
        if self.ticks % 2 == 0 or self.server.state in ("loading", "stopping"):
            self.server.poll()
        if self.ticks % 5 == 0:
            self.scan_others()
        self.sample()          # always, once a second: the popup opens with the last minutes already in its graphs
        self.refresh(menu=False)
        return True

    def sample(self):
        self.history.append(self.sampler.sample(self.server.pid if self.server.running else None))

    def scan_others(self):
        others = stats.ds4_processes(exclude={self.server.pid} if self.server.pid else set())
        if others != self.others:
            self.others = others
            self.refresh()

    def refresh(self, menu=True):
        if not hasattr(self, "tray"):
            return
        self.tray.set_state(self.icon_state())
        self.tray.set_tooltip("Dropstar — " + self.status_text(), self.tooltip_text())
        if menu:
            self.tray.menu.refresh()
        if self.popup and self.popup.get_visible():
            self.popup.update()

    # ---- texts ----
    def icon_state(self):
        st = self.server.state
        if st == "error":
            return "error"
        if st in ("loading", "stopping"):
            return "loading"
        if st in ("prefill", "decode"):
            return "busy"
        if st == "ready":
            return "ready"
        return "external" if self.others else "off"

    def status_text(self):
        s = self.server
        st = s.state
        if not self.ds4_dir:
            return _("ds4 not found")
        if st == "off":
            return _("Another ds4 is running") if self.others else _("Off")
        if st == "loading":
            since = time.monotonic() - s.started if s.started else None
            return _("Loading the model…") + (f" {int(since)} s" if since else "")
        if st == "decode":
            return f"{_('Generating')} · {s.speed:.1f} t/s"
        if st == "prefill":
            pct, tps = s.prefill
            return f"{_('Reading the prompt')} · {pct:.0f}% · {tps:.0f} t/s"
        if st == "ready":
            return _("Ready") + (f" · {_('last reply')} {s.last_speed:.1f} t/s" if s.last_speed else "")
        if st == "stopping":
            return _("Stopping…")
        return _("Error") + (f": {s.error}" if s.error else "")

    def info_text(self):
        argv = self.server.argv if self.server.running else (self.argv_for(self.selected_model())
                                                              if self.selected_model() and self.ds4_dir else None)
        if not argv:
            return ""
        parts = [f"ctx {ctx_label(int(server.option(argv, '--ctx', '-c', default='0') or 0))}"]
        parts.append("MTP" if "--mtp" in argv else _("no MTP"))
        if self.server.running and self.server.pid and self.server.ready:
            try:
                start = os.stat(f"/proc/{self.server.pid}").st_mtime
                parts.append(_("up {time}", time=duration(time.time() - start)))
            except OSError:
                pass
        return "  ·  ".join(parts)

    def banner(self):
        """(text, "warn"|"error") shown at the top of the popup, or (None, None)."""
        if not self.ds4_dir:
            return _("ds4-server was not found. Choose the ds4 folder from the tray menu."), "error"
        if self.server.state == "error" and self.server.out_of_memory:
            return _("Out of memory: ds4 was stopped. Close some programs or lower the context, then turn it on "
                     "again.") + f"\n{self.server.error}", "error"
        if self.server.state == "error" and self.server.error:
            return self.server.error, "error"
        m = self.current_model()
        if self.too_big(m):
            return _("{name} needs about {need} of GPU memory, more than the limit ({limit}).", name=m.name,
                     need=f"{m.resident:.0f} GiB", limit=f"{self.gpu_limit() / GIB:.0f} GiB"), "warn"
        if self.memory_short(m) and self.server.state == "off":
            return self.memory_text(m), "warn"
        if self.others:
            pid, what = self.others[0]
            return _("{what} (pid {pid}) is using the GPU: a second model may not fit.", what=what, pid=pid), "warn"
        return None, None

    def tooltip_text(self):
        lines = []
        m = self.current_model()
        if m:
            lines.append(m.name)
        info = self.info_text()
        if info:
            lines.append(info)
        if self.server.running:
            lines.append(self.server.url)
        return "\n".join(lines)

    # ---- tray menu ----
    def menu_layout(self):
        st = self.server.state
        running = self.server.running
        entries = [dict(label=self.status_text(), icon="dialog-information", enabled=False)]
        if not self.ds4_dir:
            entries.append(dict(label=_("Choose the ds4 folder…"), icon="folder-open", action=self.choose_ds4_dir))
        elif running:
            entries.append(dict(label=_("Turn ds4 off"), icon="media-playback-stop", action=self.turn_off,
                                enabled=st != "stopping"))
        else:
            entries.append(dict(label=_("Turn ds4 on"), icon="media-playback-start", action=self.turn_on))
        if self.pending_restart():
            entries.append(dict(label=_("Restart ds4 to apply the changes"), icon="view-refresh",
                                action=self.apply_changes))
        for pid, what in self.others:
            entries.append(dict(label=f"{what}: " + _("Stop it (pid {pid})", pid=pid), icon="process-stop",
                                action=lambda pid=pid: self.stop_other(pid)))
        entries.append(None)

        current = self.selected_model()
        model_items = [dict(label=self.model_label(m), toggle=("radio", current is not None and m.path == current.path),
                            action=lambda p=m.path: self.choose_model(p)) for m in self.models]
        if not model_items:
            model_items = [dict(label=_("No models found in {dir}", dir=os.path.join(self.ds4_dir or "ds4", "gguf")),
                                enabled=False)]
        entries.append(dict(label=f"{_('Model')}: {current.name if current else '—'}", icon="drive-harddisk",
                            children=model_items + [None, dict(label=_("Open the models folder"), icon="folder-open",
                                                               action=self.open_models_folder)]))
        ctx = int(self.conf.get("ctx", 32768))
        ctx_items = [dict(label=ctx_label(n), toggle=("radio", n == ctx), action=lambda n=n: self.set_conf("ctx", n))
                     for n in CTX_CHOICES]
        limit = self.gpu_limit()
        if limit and limit < 40 * GIB:
            ctx_items += [None, dict(label=_("Above 32K the default GPU memory limit (half the RAM) is usually too small"),
                                     enabled=False)]
        entries.append(dict(label=f"{_('Context')}: {ctx_label(ctx)}", icon="format-justify-fill", children=ctx_items))
        entries.append(dict(label=_("Multi-token prediction (faster)"), toggle=("checkmark", bool(self.conf.get("mtp"))),
                            action=lambda: self.set_conf("mtp", not self.conf.get("mtp"))))
        active = self.profiles.active()
        if active:
            names = {"power-saver": _("Power saver"), "balanced": _("Balanced"), "performance": _("Performance")}
            entries.append(dict(label=f"{_('Power profile')}: {names.get(active, active)}", icon="battery-profile-performance",
                                children=[dict(label=names.get(p, p), toggle=("radio", p == active),
                                               action=lambda p=p: self.profiles.set(p))
                                          for p in self.profiles.available()]))
        entries.append(None)
        entries.append(dict(label=_("System resources…"), icon="utilities-system-monitor",
                            action=lambda: self.toggle_popup() if not (self.popup and self.popup.get_visible()) else None))
        entries.append(dict(label=_("Show the log"), icon="utilities-terminal", action=self.show_log))
        entries.append(dict(label=_("Copy the API address"), icon="edit-copy", action=self.copy_api))
        entries.append(None)
        entries.append(dict(label=_("Start at login"), toggle=("checkmark", self.autostart()),
                            action=lambda: self.set_autostart(not self.autostart())))
        entries.append(dict(label=_("Quit Dropstar"), icon="application-exit", action=self.quit))
        return entries


def version():
    return f"Dropstar {__version__}"
