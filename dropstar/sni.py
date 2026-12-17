"""The tray icon: a StatusNotifierItem with a com.canonical.dbusmenu menu, spoken directly over D-Bus with Gio.
Works in KDE Plasma, in shells with an SNI tray (DankMaterialShell, Waybar, …) and in GNOME with the AppIndicator
extension.

Left click (Activate) opens the resources popup, middle click (SecondaryActivate) turns ds4 on or off, right click
shows the menu described by App.menu_layout().
"""
import os

from gi.repository import Gio, GLib

from . import icon

MENU_PATH = "/MenuBar"
SNI_PATH = "/StatusNotifierItem"
WATCHER = "org.kde.StatusNotifierWatcher"

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
    <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  </interface>
</node>
"""

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewTitle"/>
  </interface>
</node>
"""


class Menu:
    """layout() returns a list of entries: None = separator, or a dict with label and optionally icon, action,
    toggle=("radio"|"checkmark", checked), enabled=False and children=[…] for a submenu.

    Plasma's dbusmenu client puts every radio item in a group of its own and does not untick the others by itself:
    every changed toggle-state is sent (ItemsPropertiesUpdated) and AboutToShow always asks for a refetch."""

    def __init__(self, bus, layout):
        self.bus, self.layout = bus, layout
        self.revision = 1
        self.items, self.actions = {}, {}
        self.build()
        info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        bus.register_object(MENU_PATH, info, self.method, self.property, None)

    def build(self):
        old = self.items
        self.items, self.actions, self.next_id = {}, {}, 1
        self.items[0] = ({"children-display": "submenu"}, [self.add(e) for e in self.layout()])
        return old

    def add(self, e):
        i = self.next_id
        self.next_id += 1
        if e is None:
            self.items[i] = ({"type": "separator"}, [])
            return i
        props = {"label": e["label"].replace("_", "__")}          # a single _ marks a mnemonic
        if e.get("icon"):
            props["icon-name"] = e["icon"]
        if "toggle" in e:
            props["toggle-type"] = e["toggle"][0]
            props["toggle-state"] = 1 if e["toggle"][1] else 0
        if e.get("enabled") is False:
            props["enabled"] = False
        if "children" in e:
            props["children-display"] = "submenu"
        if e.get("action"):
            self.actions[i] = e["action"]
        self.items[i] = (props, [])
        self.items[i][1].extend(self.add(c) for c in e.get("children", []))
        return i

    @staticmethod
    def props_variant(props):
        return {k: GLib.Variant("b" if isinstance(v, bool) else "i" if isinstance(v, int) else "s", v)
                for k, v in props.items()}

    def variant(self, i, depth):
        props, children = self.items[i]
        sub = [GLib.Variant("(ia{sv}av)", self.variant(c, depth - 1)) for c in children] if depth != 0 else []
        return (i, self.props_variant(props), sub)

    def refresh(self):
        old = self.build()
        if {i: c for i, (_, c) in old.items()} != {i: c for i, (_, c) in self.items.items()}:
            self.revision += 1
            self.bus.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                                 GLib.Variant("(ui)", (self.revision, 0)))
            return True
        changed = [(i, self.props_variant(p)) for i, (p, _) in self.items.items() if old.get(i, ({},))[0] != p]
        if changed:
            self.bus.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "ItemsPropertiesUpdated",
                                 GLib.Variant("(a(ia{sv})a(ias))", (changed, [])))
        return bool(changed)

    def property(self, conn, sender, path, iface, name):
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(name)

    def clicked(self, i):
        action = self.actions.get(i)
        if action:
            # default priority, not idle: while ds4 generates the main loop is busy with animations and log lines
            GLib.idle_add(lambda: (action(), self.refresh()) and False, priority=GLib.PRIORITY_DEFAULT)

    def method(self, conn, sender, path, iface, name, param, inv):
        a = param.unpack()
        if name == "GetLayout":
            root = a[0] if a[0] in self.items else 0
            inv.return_value(GLib.Variant("(u(ia{sv}av))", (self.revision, self.variant(root, a[1]))))
        elif name == "GetGroupProperties":
            ids = a[0] or list(self.items)
            inv.return_value(GLib.Variant("(a(ia{sv}))", ([self.variant(i, 0)[:2] for i in ids if i in self.items],)))
        elif name == "GetProperty":
            v = self.variant(a[0], 0)[1].get(a[1]) if a[0] in self.items else None
            inv.return_value(GLib.Variant("(v)", (v if v is not None else GLib.Variant("s", ""),)))
        elif name == "Event":
            inv.return_value(None)
            if a[1] == "clicked":
                self.clicked(a[0])
        elif name == "EventGroup":
            inv.return_value(GLib.Variant("(ai)", ([],)))
            for i, event, _d, _t in a[0]:
                if event == "clicked":
                    self.clicked(i)
        elif name == "AboutToShow":
            self.refresh()
            inv.return_value(GLib.Variant("(b)", (True,)))
        elif name == "AboutToShowGroup":
            self.refresh()
            inv.return_value(GLib.Variant("(aiai)", ([i for i in a[0] if i in self.items], [])))
        else:
            inv.return_value(None)


class Tray:
    def __init__(self, bus, app):
        self.bus, self.app = bus, app
        self.state = None
        self.frames = icon.tray_frames("off")
        self.frame = 0
        self.timer = 0
        self.tooltip = ("Dropstar", "")
        self.menu = Menu(bus, app.menu_layout)
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        info = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        bus.register_object(SNI_PATH, info, self.method, self.property, None)
        Gio.bus_own_name_on_connection(bus, self.name, Gio.BusNameOwnerFlags.NONE, None, None)
        Gio.bus_watch_name_on_connection(bus, WATCHER, Gio.BusNameWatcherFlags.NONE, lambda *a: self.register(), None)

    def register(self):
        self.bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (self.name,)), None, Gio.DBusCallFlags.NONE, -1, None, None)

    def set_state(self, state):
        if state == self.state:
            return
        self.state = state
        self.frames, self.frame = icon.tray_frames(state), 0
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if len(self.frames) > 1:
            self.timer = GLib.timeout_add(icon.FRAME_MS[state], self.animate)
        self.signal("NewIcon")

    def animate(self):
        self.frame = (self.frame + 1) % len(self.frames)
        self.signal("NewIcon")
        return True

    def set_tooltip(self, title, text):
        if (title, text) != self.tooltip:
            self.tooltip = (title, text)
            self.signal("NewToolTip")
            self.signal("NewTitle")

    def signal(self, name):
        self.bus.emit_signal(None, SNI_PATH, "org.kde.StatusNotifierItem", name, None)

    def property(self, conn, sender, path, iface, name):
        if name == "IconPixmap":
            return GLib.Variant("a(iiay)", self.frames[self.frame % len(self.frames)])
        if name == "ToolTip":
            return GLib.Variant("(sa(iiay)ss)", ("", [], *self.tooltip))
        if name == "ItemIsMenu":
            return GLib.Variant("b", False)
        if name == "Menu":
            return GLib.Variant("o", MENU_PATH)
        values = {"Category": "ApplicationStatus", "Id": "dropstar", "Title": self.tooltip[0], "Status": "Active",
                  "IconName": ""}
        return GLib.Variant("s", values.get(name, ""))

    def method(self, conn, sender, path, iface, name, param, inv):
        inv.return_value(None)
        if name == "Activate":
            x, y = param.unpack()
            GLib.idle_add(lambda: self.app.toggle_popup(x, y) and False, priority=GLib.PRIORITY_DEFAULT)
        elif name == "SecondaryActivate":
            GLib.idle_add(lambda: self.app.toggle_server() and False, priority=GLib.PRIORITY_DEFAULT)
