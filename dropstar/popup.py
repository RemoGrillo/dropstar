"""The popup that opens from the tray icon: ds4's state and controls, then live graphs of the system resources.

It is a layer-shell surface (gtk4-layer-shell) where the compositor supports it, so it can sit next to the tray in
KDE Plasma, Hyprland, Sway…; elsewhere (GNOME) it is an ordinary window.
"""
import os
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Rsvg", "2.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango, PangoCairo, Rsvg

from . import icon
from .i18n import _

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell
except (ValueError, ImportError):
    LayerShell = None

WIDTH = 384
GAP = 6
DESKTOPS = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")

CSS = """
window.dropstar { background: transparent; }
.ds-card { background: rgb(17, 19, 25); border-radius: 16px; border: 1px solid rgba(255, 255, 255, 0.09);
           padding: 14px 16px 12px 16px; color: #e7eaf0; }
.ds-title { font-weight: 800; font-size: 15px; letter-spacing: 0.4px; }
.ds-status { font-size: 12px; color: rgba(231, 234, 240, 0.72); }
.ds-small { font-size: 11px; color: rgba(231, 234, 240, 0.55); }
.ds-section { font-size: 11px; font-weight: 700; color: rgba(231, 234, 240, 0.45); letter-spacing: 0.8px; }
.ds-banner { border-radius: 9px; padding: 7px 9px; font-size: 12px; }
.ds-banner.warn { background: rgba(255, 176, 32, 0.13); color: #ffcf70; }
.ds-banner.error { background: rgba(255, 77, 94, 0.14); color: #ff9aa5; }
.ds-card separator { background: rgba(255, 255, 255, 0.07); min-height: 1px; margin: 4px 0; }
.ds-card dropdown > button, .ds-card button { min-height: 28px; padding: 2px 10px; border-radius: 8px;
           background: rgba(255, 255, 255, 0.07); color: #e7eaf0; border: none; box-shadow: none; }
.ds-card button:hover { background: rgba(255, 255, 255, 0.12); }
.ds-card button:checked { background: rgba(94, 200, 255, 0.28); color: #ffffff; }
.ds-card .linked > button { border-radius: 0; }
.ds-card .linked > button:first-child { border-radius: 8px 0 0 8px; }
.ds-card .linked > button:last-child { border-radius: 0 8px 8px 0; }
.ds-card button.ds-apply { background: rgba(94, 200, 255, 0.25); }
.ds-card switch { background: rgba(255, 255, 255, 0.14); border: none; }
.ds-card switch:checked { background: #3aa7e8; }
.ds-card switch slider { background: #ffffff; min-width: 20px; min-height: 20px; }
.ds-url { font-family: monospace; font-size: 11px; color: rgba(231, 234, 240, 0.7); }
"""

COLORS = {"gpu": "#ff6b8b", "gtt": "#ffb347", "cpu": "#5ec8ff", "ram": "#7ee787", "power": "#c39bff"}


def debug(text):
    if os.environ.get("DROPSTAR_DEBUG"):
        print(f"dropstar: {text}", flush=True)


def rgba(hexa, alpha=1.0):
    h = hexa.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (alpha,)


def gib(b):
    return f"{b / 1024 ** 3:.1f}"


def gib_text(b):
    return f"{b / 1024 ** 3:.1f} GiB"


class Meter(Gtk.DrawingArea):
    """A title, its value, and the recent history as a filled line graph. Optionally a threshold: a dashed line
    across the graph, the part of the graph above it in red, and a caption below (red when the threshold is
    exceeded)."""

    RED = "#ff4d5e"
    HEIGHT, CAPTION = 50, 17

    def __init__(self, title, color):
        super().__init__()
        self.title, self.color = title, color
        self.text, self.points = "", []
        self.threshold, self.caption, self.over = None, "", False
        self.set_content_height(self.HEIGHT)
        self.set_hexpand(True)
        self.set_draw_func(self.draw)

    def set(self, text, points, threshold=None, caption="", over=False):
        """threshold: 0..1 on the graph's scale, or None."""
        if bool(caption) != bool(self.caption):
            self.set_content_height(self.HEIGHT + (self.CAPTION if caption else 0))
        self.text, self.points = text, points
        self.threshold, self.caption, self.over = threshold, caption, over
        self.queue_draw()

    def draw(self, _area, cr, w, h):
        layout = self.create_pango_layout(None)
        layout.set_markup(f'<span size="small" weight="bold">{GLib.markup_escape_text(self.title)}</span>', -1)
        cr.set_source_rgba(0.906, 0.918, 0.941, 0.9)
        cr.move_to(0, 0)
        PangoCairo.show_layout(cr, layout)
        layout.set_markup(f'<span size="small">{GLib.markup_escape_text(self.text)}</span>', -1)
        layout.set_ellipsize(Pango.EllipsizeMode.START)
        layout.set_width(int((w - 70) * Pango.SCALE))
        tw = layout.get_pixel_size()[0]
        cr.set_source_rgba(0.906, 0.918, 0.941, 0.72)
        cr.move_to(w - tw, 0)
        PangoCairo.show_layout(cr, layout)
        top, bottom = 20, h - 2 - (self.CAPTION if self.caption else 0)
        gh = bottom - top
        cr.set_source_rgba(1, 1, 1, 0.045)
        self.rounded(cr, 0, top, w, gh, 6)
        cr.fill()
        if self.caption:
            layout = self.create_pango_layout(None)
            layout.set_markup(f'<span size="small">{GLib.markup_escape_text(self.caption)}</span>', -1)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            layout.set_width(int(w * Pango.SCALE))
            cr.set_source_rgba(*(rgba("#ff8a95") if self.over else (0.906, 0.918, 0.941, 0.55)))
            cr.move_to(0, bottom + 3)
            PangoCairo.show_layout(cr, layout)

        def y_of(p):
            return bottom - max(0.0, min(1.0, p or 0.0)) * (gh - 3)

        y_t = y_of(self.threshold) if self.threshold is not None else None
        pts = [p for p in self.points if p is not None]
        if len(self.points) >= 2 and pts:
            n = len(self.points)
            step = w / (HISTORY - 1)
            x0 = w - (n - 1) * step
            coords = [(x0 + i * step, y_of(p)) for i, p in enumerate(self.points)]
            cr.save()
            self.rounded(cr, 0, top, w, gh, 6)
            cr.clip()
            # below the threshold in the meter's colour, above it in red
            bands = [(top, gh, self.color)] if y_t is None else [(y_t, bottom - y_t, self.color), (top, y_t - top, self.RED)]
            for y, bh, color in bands:
                cr.save()
                cr.rectangle(0, y, w, bh)
                cr.clip()
                cr.move_to(coords[0][0], bottom)
                for x, y2 in coords:
                    cr.line_to(x, y2)
                cr.line_to(coords[-1][0], bottom)
                cr.close_path()
                cr.set_source_rgba(*rgba(color, 0.22 if color == self.color else 0.4))
                cr.fill()
                cr.move_to(*coords[0])
                for x, y2 in coords[1:]:
                    cr.line_to(x, y2)
                cr.set_source_rgba(*rgba(color, 0.95))
                cr.set_line_width(1.6)
                cr.stroke()
                cr.restore()
            cr.restore()
        if y_t is not None:
            cr.save()
            cr.set_line_width(1.3)
            if self.over:
                cr.set_source_rgba(*rgba(self.RED))
            else:
                cr.set_source_rgba(1, 1, 1, 0.5)
                cr.set_dash([4, 3])
            cr.move_to(1, round(y_t) + 0.5)
            cr.line_to(w - 1, round(y_t) + 0.5)
            cr.stroke()
            cr.restore()
        if len(self.points) >= 2 and pts:
            last = coords[-1]
            over = y_t is not None and last[1] < y_t
            cr.arc(last[0] - 2, last[1], 2.4, 0, 6.2832)
            cr.set_source_rgba(*rgba(self.RED if over else self.color))
            cr.fill()

    @staticmethod
    def rounded(cr, x, y, w, h, r):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -1.5708, 0)
        cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
        cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
        cr.arc(x + r, y + r, r, 3.1416, 4.7124)
        cr.close_path()


HISTORY = 90          # samples shown in the graphs (one a second while the popup is open)


class DropIcon(Gtk.DrawingArea):
    def __init__(self, size):
        super().__init__()
        self.state, self.frame = "off", 0
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_draw_func(self.draw)
        self.timer = 0

    def set_state(self, state):
        if state != self.state:
            self.state, self.frame = state, 0
            self.queue_draw()
        if state in icon.FRAMES and not self.timer:
            self.timer = GLib.timeout_add(icon.FRAME_MS[state], self.animate)

    def animate(self):
        if self.state not in icon.FRAMES or not self.get_mapped():
            self.timer = 0
            return False
        self.frame += 1
        self.queue_draw()
        return True

    def draw(self, _area, cr, w, h):
        handle = Rsvg.Handle.new_from_data(icon.svg(self.state, 64, self.frame).encode())
        rect = Rsvg.Rectangle()
        rect.x, rect.y, rect.width, rect.height = 0, 0, w, h
        handle.render_document(cr, rect)


class Popup(Gtk.Window):
    def __init__(self, app):
        super().__init__(application=app, title="Dropstar", resizable=False, decorated=False)
        self.app = app
        self.add_css_class("dropstar")
        self.updating = False
        self.had_focus = False
        self.popover_seen = 0.0
        self.last_click = (0, 0)
        self.model_paths = []
        self.layer = bool(LayerShell and LayerShell.is_supported())
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if self.layer:
            LayerShell.init_for_window(self)
            LayerShell.set_namespace(self, "dropstar")
            LayerShell.set_layer(self, LayerShell.Layer.TOP)
            LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.ON_DEMAND)
        self.set_default_size(WIDTH, -1)
        self.build()
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, key, _code, _mods: key == Gdk.KEY_Escape and (self.close_popup() or True))
        self.add_controller(keys)
        self.connect("notify::is-active", self.focus_changed)
        self.connect("close-request", lambda *a: self.close_popup() or True)

    # ---- layout ----
    def build(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("ds-card")
        card.set_size_request(WIDTH, -1)
        self.set_child(card)

        head = Gtk.Box(spacing=10)
        self.drop = DropIcon(40)
        head.append(self.drop)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        title = Gtk.Label(label="Dropstar", xalign=0)
        title.add_css_class("ds-title")
        self.status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.status.add_css_class("ds-status")
        titles.append(title)
        titles.append(self.status)
        head.append(titles)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.switch.connect("notify::active", self.switched)
        head.append(self.switch)
        card.append(head)

        self.models = Gtk.DropDown.new_from_strings([])
        self.models.set_hexpand(True)
        self.models.connect("notify::selected", self.model_chosen)
        card.append(self.models)
        self.info = Gtk.Label(xalign=0, wrap=True)
        self.info.add_css_class("ds-small")
        card.append(self.info)

        self.banner_box = Gtk.Box(spacing=8)
        self.banner = Gtk.Label(xalign=0, wrap=True, hexpand=True)
        self.banner.add_css_class("ds-banner")
        self.apply = Gtk.Button(label=_("Apply"), valign=Gtk.Align.CENTER)
        self.apply.add_css_class("ds-apply")
        self.apply.connect("clicked", lambda *a: self.app.apply_changes())
        self.banner_box.append(self.banner)
        self.banner_box.append(self.apply)
        card.append(self.banner_box)

        card.append(Gtk.Separator())
        self.meters = {
            "gpu": Meter(_("GPU"), COLORS["gpu"]),
            "gtt": Meter(_("GPU memory"), COLORS["gtt"]),
            "cpu": Meter(_("CPU"), COLORS["cpu"]),
            "ram": Meter(_("RAM"), COLORS["ram"]),
            "power": Meter(_("Power"), COLORS["power"]),
        }
        for m in self.meters.values():
            card.append(m)
        card.append(Gtk.Separator())

        prof = Gtk.Box(spacing=8)
        label = Gtk.Label(label=_("Power profile"), xalign=0, hexpand=True)
        label.add_css_class("ds-small")
        prof.append(label)
        self.profile_box = Gtk.Box()
        self.profile_box.add_css_class("linked")
        self.profile_buttons = {}
        group = None
        for key, text in (("power-saver", _("Power saver")), ("balanced", _("Balanced")),
                          ("performance", _("Performance"))):
            b = Gtk.ToggleButton(label=text)
            if group:
                b.set_group(group)
            group = group or b
            b.connect("toggled", self.profile_chosen, key)
            self.profile_buttons[key] = b
            self.profile_box.append(b)
        prof.append(self.profile_box)
        card.append(prof)

        foot = Gtk.Box(spacing=6)
        self.url = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END, selectable=False)
        self.url.add_css_class("ds-url")
        foot.append(self.url)
        self.copy = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text=_("Copy the API address"))
        self.copy.connect("clicked", self.copy_url)
        log = Gtk.Button(icon_name="utilities-terminal-symbolic", tooltip_text=_("Show the log"))
        log.connect("clicked", lambda *a: self.app.show_log())
        foot.append(self.copy)
        foot.append(log)
        card.append(foot)

    # ---- showing and hiding ----
    def place(self, x, y):
        if not self.layer:
            return
        display = self.get_display()
        monitors = display.get_monitors()
        mon = None
        if x or y:
            mon, x, y = self.monitor_at(monitors, x, y)
        where = str(self.app.conf.get("popup_position", "auto"))
        if where == "auto" and mon:
            g = mon.get_geometry()
            where = ("top" if y < g.y + g.height / 2 else "bottom") + "-" + ("left" if x < g.x + g.width / 2 else "right")
            near = True
        else:
            if where == "auto":
                where = "bottom-right" if "KDE" in DESKTOPS else "top-right"
            near = False
        vertical, horizontal = where.split("-") if "-" in where else ("top", "right")
        LayerShell.set_monitor(self, mon)
        E = LayerShell.Edge
        for edge in (E.TOP, E.BOTTOM, E.LEFT, E.RIGHT):
            LayerShell.set_anchor(self, edge, False)
            LayerShell.set_margin(self, edge, 0)
        v_edge = E.TOP if vertical == "top" else E.BOTTOM
        h_edge = E.LEFT if horizontal == "left" else E.RIGHT
        LayerShell.set_anchor(self, v_edge, True)
        LayerShell.set_anchor(self, h_edge, True)
        # the compositor already keeps layer surfaces clear of the panels (KWin does it for Plasma's panels too):
        # the margin is just the gap from the panel's edge
        v_margin = h_margin = GAP
        if near:
            g = mon.get_geometry()
            centre = x - g.x - WIDTH / 2 if horizontal == "left" else g.x + g.width - x - WIDTH / 2
            h_margin = int(max(GAP, centre))
        LayerShell.set_margin(self, v_edge, int(v_margin))
        LayerShell.set_margin(self, h_edge, int(h_margin))
        debug(f"placed {where} on {mon.get_connector() if mon else 'any'}: margins v={v_margin} h={h_margin}")

    @staticmethod
    def monitor_at(monitors, x, y):
        """The monitor under the clicked tray icon, and the click in its logical coordinates. Trays disagree on the
        units: Plasma sends device pixels (a 175% screen reports 4534 where the logical x is 2591)."""
        items = [monitors.get_item(i) for i in range(monitors.get_n_items())]
        for m in items:
            g = m.get_geometry()
            if g.x <= x < g.x + g.width and g.y <= y < g.y + g.height:
                return m, x, y
        for m in items:
            g, k = m.get_geometry(), m.get_scale()
            if g.x * k <= x < (g.x + g.width) * k and g.y * k <= y < (g.y + g.height) * k:
                return m, x / k, y / k
        return None, x, y

    def toggle(self, x=0, y=0):
        debug(f"toggle at {x},{y} (layer-shell: {self.layer})")
        self.last_click = (x, y)
        if self.get_visible():
            self.close_popup()
            return
        self.place(x, y)
        self.had_focus = False
        self.update()
        self.present()

    def save_png(self, path, scale=2):
        """Renders the popup as GTK draws it into a PNG (README screenshots: no desktop behind, corners transparent).
        Right after a frame is painted: while something animates, the render nodes are dropped until the next one."""
        hidden = not self.get_visible()
        if hidden:                                          # show it for the time of the shot
            self.place(*self.last_click)
            self.update()
            self.present()

        def painted(clock):
            clock.disconnect(self.shot_handler)
            self.render_png(path, scale)
            if hidden:
                self.close_popup()

        def mapped(*_a):
            clock = self.get_frame_clock()
            self.shot_handler = clock.connect("after-paint", painted)
            self.queue_draw()
            return False

        GLib.timeout_add(300 if hidden else 0, mapped)

    def render_png(self, path, scale):
        paintable = Gtk.WidgetPaintable.new(self.get_child())
        w, h = paintable.get_intrinsic_width(), paintable.get_intrinsic_height()      # with padding and border
        debug(f"snapshot: visible={self.get_visible()} mapped={self.get_child().get_mapped()} size={w}x{h}")
        if not (w and h):
            return
        snap = Gtk.Snapshot()
        snap.scale(scale, scale)
        paintable.snapshot(snap, w, h)
        rect = Graphene.Rect()
        rect.init(0, 0, w * scale, h * scale)
        texture = self.get_renderer().render_texture(snap.to_node(), rect)
        texture.save_to_png(path)
        debug(f"saved {w * scale}x{h * scale} to {path}")

    def close_popup(self):
        self.set_visible(False)

    def focus_changed(self, *_a):
        debug(f"popup active: {self.is_active()}")
        if self.is_active():
            self.had_focus = True
        elif self.had_focus and self.get_visible():
            GLib.timeout_add(150, self.maybe_close)        # give a popover that took the focus the time to map

    def open_popover(self, widget=None):
        """A popover open inside the popup (the model list): it takes the keyboard focus, which is not a click
        outside."""
        widget = widget or self
        child = widget.get_first_child()
        while child:
            if isinstance(child, Gtk.Popover) and child.get_mapped():
                return True
            if self.open_popover(child):
                return True
            child = child.get_next_sibling()
        return False

    def maybe_close(self):
        if not self.get_visible() or self.is_active():
            return False
        if self.open_popover():
            self.popover_seen = time.monotonic()
        if time.monotonic() - self.popover_seen < 0.5:
            # look again once the popover is gone: focus back here = keep open, elsewhere = a click outside
            GLib.timeout_add(250, self.maybe_close)
            return False
        self.close_popup()
        return False

    # ---- user actions ----
    def switched(self, sw, _p):
        if not self.updating:
            self.app.turn_on() if sw.get_active() else self.app.turn_off()

    def model_chosen(self, dd, _p):
        i = dd.get_selected()
        if not self.updating and 0 <= i < len(self.model_paths):
            self.app.choose_model(self.model_paths[i])

    def profile_chosen(self, button, key):
        if not self.updating and button.get_active():
            self.app.profiles.set(key)

    def copy_url(self, *_a):
        self.get_clipboard().set(self.app.server.url if self.app.server.running else self.app.api_url())
        self.copy.set_icon_name("object-select-symbolic")
        GLib.timeout_add(1200, lambda: self.copy.set_icon_name("edit-copy-symbolic") and False)

    # ---- refresh ----
    def update(self):
        app = self.app
        self.updating = True
        try:
            self.drop.set_state(app.icon_state())
            self.status.set_label(app.status_text())
            st = app.server.state
            self.switch.set_active(st in ("loading", "ready", "prefill", "decode"))
            self.switch.set_sensitive(bool(app.ds4_dir) and st != "stopping")
            paths = [m.path for m in app.models]
            if paths != self.model_paths:
                self.model_paths = paths
                self.models.set_model(Gtk.StringList.new([app.model_label(m) for m in app.models]))
            current = app.current_model()
            if current and current.path in self.model_paths:
                self.models.set_selected(self.model_paths.index(current.path))
            self.models.set_sensitive(bool(self.model_paths) and st != "stopping")
            self.info.set_label(app.info_text())
            banner, kind = app.banner()
            self.banner.set_label(banner or "")
            for k in ("warn", "error"):
                (self.banner.add_css_class if k == kind else self.banner.remove_css_class)(k)
            self.apply.set_visible(app.pending_restart())
            self.banner.set_visible(bool(banner))
            self.banner_box.set_visible(bool(banner) or app.pending_restart())
            if app.pending_restart() and not banner:
                self.banner.set_label(_("Restart ds4 to apply the changes"))
                self.banner.add_css_class("warn")
                self.banner.set_visible(True)
            active = app.profiles.active()
            self.profile_box.get_parent().set_visible(active is not None)
            for key, b in self.profile_buttons.items():
                b.set_active(key == active)
                b.set_visible(key in (app.profiles.available() or [key]))
            self.url.set_label(app.server.url if app.server.running else app.api_url())
            self.update_meters()
        finally:
            self.updating = False

    def update_meters(self):
        hist = list(self.app.history)[-HISTORY:]
        s = hist[-1] if hist else {}
        m = self.meters

        def series(fn):
            out = []
            for h in hist:
                try:
                    out.append(fn(h))
                except (KeyError, TypeError, ZeroDivisionError):
                    out.append(None)
            return out

        has_gpu = s.get("gpu") is not None
        m["gpu"].set_visible(has_gpu)
        m["gtt"].set_visible(has_gpu)
        if has_gpu:
            parts = [f"{s['gpu']}%"]
            if s.get("gpu_clock"):
                parts.append(f"{s['gpu_clock'] / 1000:.2f} GHz")
            if s.get("gpu_temp") is not None:
                parts.append(f"{s['gpu_temp']:.0f} °C")
            m["gpu"].set("  ·  ".join(parts), series(lambda h: h["gpu"] / 100))
            text = f"{gib(s['gtt_used'])} / {gib_text(s['gtt_total'])}"
            if s.get("proc_gpu_mem"):
                text = _("ds4 uses {size}", size=gib_text(s["proc_gpu_mem"])) + "  ·  " + text
            m["gtt"].set(text, series(lambda h: h["gtt_used"] / h["gtt_total"]))
        if "cpu" in s:
            parts = [f"{s['cpu']:.0f}%"]
            if s.get("cpu_temp") is not None:
                parts.append(f"{s['cpu_temp']:.0f} °C")
            if s.get("proc_cpu") is not None:
                parts.insert(1, f"ds4 {s['proc_cpu']:.0f}%")
            m["cpu"].set("  ·  ".join(parts), series(lambda h: h["cpu"] / 100))
        if s:
            text = f"{gib(s['mem_used'])} / {gib_text(s['mem_total'])}"
            if s.get("swap_used", 0) > 64 * 1024 ** 2:
                text += f"  ·  {_('swap')} {gib_text(s['swap_used'])}"
            limit = self.app.ram_threshold()
            if limit:
                cap, _need, name = limit
                over = s["mem_used"] - cap
                caption = (_("{model}: {over} too many in use", model=name, over=gib_text(over)) if over > 0 else
                           _("{model} fits: {spare} to spare", model=name, spare=gib_text(-over)))
                m["ram"].set(text, series(lambda h: h["mem_used"] / h["mem_total"]), cap / s["mem_total"], caption,
                             over > 0)
            else:
                m["ram"].set(text, series(lambda h: h["mem_used"] / h["mem_total"]))
        parts = []
        if s.get("gpu_power") is not None:
            parts.append(f"SoC {s['gpu_power']:.0f} W")
        bat = self.app.battery.info()
        if bat:
            pct, state, rate = bat
            b = f"{_('battery')} {pct:.0f}%"
            if state == "discharging" and rate:
                b += f" −{rate:.0f} W"
            elif state in ("charging", "full"):
                b += f" ({_('charging') if state == 'charging' else _('on AC')})"
            parts.append(b)
        m["power"].set_visible(bool(parts))
        peak = max([h.get("gpu_power") or 0 for h in hist] + [60])
        m["power"].set("  ·  ".join(parts), series(lambda h: h["gpu_power"] / peak))
