"""D-Bus services: power-profiles-daemon, UPower's battery, desktop notifications."""
from gi.repository import Gio, GLib

PROFILES = (
    ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
)


def _proxy(bus, name, path, iface):
    try:
        p = Gio.DBusProxy.new_for_bus_sync(bus, Gio.DBusProxyFlags.NONE, None, name, path, iface, None)
        return p if p.get_name_owner() else None
    except GLib.Error:
        return None


class PowerProfiles:
    """The active power profile (power-saver, balanced, performance). On this kind of machine it changes ds4's
    speed a lot: the GPU clock follows the profile."""

    def __init__(self, on_change):
        self.proxy, self.iface = None, None
        for name, path in PROFILES:
            self.proxy = _proxy(Gio.BusType.SYSTEM, name, path, name)
            if self.proxy:
                self.iface = name
                self.proxy.connect("g-properties-changed", lambda *a: on_change())
                break

    def active(self):
        v = self.proxy.get_cached_property("ActiveProfile") if self.proxy else None
        return v.unpack() if v else None

    def available(self):
        v = self.proxy.get_cached_property("Profiles") if self.proxy else None
        return [p.get("Profile") for p in v.unpack()] if v else []

    def set(self, profile):
        if self.proxy and profile != self.active():
            self.proxy.call("org.freedesktop.DBus.Properties.Set",
                            GLib.Variant("(ssv)", (self.iface, "ActiveProfile", GLib.Variant("s", profile))),
                            Gio.DBusCallFlags.NONE, -1, None, None)


class Battery:
    """UPower's display device: the combined battery of the machine, if it has one."""

    def __init__(self, on_change):
        self.proxy = _proxy(Gio.BusType.SYSTEM, "org.freedesktop.UPower", "/org/freedesktop/UPower/devices/DisplayDevice",
                            "org.freedesktop.UPower.Device")
        if self.proxy:
            self.proxy.connect("g-properties-changed", lambda *a: on_change())

    def _get(self, name):
        v = self.proxy.get_cached_property(name) if self.proxy else None
        return v.unpack() if v is not None else None

    def info(self):
        """(percent, state, watts) or None. state: charging, discharging, full or other."""
        if not self._get("IsPresent"):
            return None
        state = {1: "charging", 2: "discharging", 4: "full"}.get(self._get("State"), "other")
        return self._get("Percentage"), state, self._get("EnergyRate")


class Notifier:
    def __init__(self, app_name, icon):
        self.app_name, self.icon = app_name, icon
        self.ids = {}

    def send(self, key, summary, body="", urgent=False):
        """One notification per key: a new one replaces the previous with the same key."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        except GLib.Error:
            return
        hints = {"urgency": GLib.Variant("y", 2 if urgent else 1)}

        def done(conn, res):
            try:
                self.ids[key] = conn.call_finish(res).unpack()[0]
            except GLib.Error:
                pass

        bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                 "Notify", GLib.Variant("(susssasa{sv}i)", (self.app_name, self.ids.get(key, 0), self.icon, summary,
                                                           body, [], hints, -1)),
                 GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, -1, None, done)
