"""The Droplet (水滴), the Trisolaran probe from Liu Cixin's The Dark Forest: a mirror-smooth teardrop, here tilted
like a falling star. Drawn as SVG in every state, then rasterised for the tray (StatusNotifierItem wants ARGB
pixmaps) or rendered straight onto a cairo context in the popup."""
import math

import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib

# a teardrop 50 units tall: tip at the top, round body below; the group tilts it towards the upper right
DROP = "M32 5 C33.6 15.5 47 27 47 40 A15 15 0 0 1 17 40 C17 27 30.4 15.5 32 5 Z"
TILT = 'transform="translate(3 1) rotate(28 32 32)"'
SPARK = ("M{x} {y0} C{x} {a1} {b0} {y} {x1} {y} C{b0} {y} {x} {a2} {x} {y1} "
         "C{x} {a2} {c0} {y} {x0} {y} C{c0} {y} {x} {a1} {x} {y0} Z")

FILLS = {
    "chrome": [(0, "#ffffff"), (0.32, "#e2e9f2"), (0.55, "#7f90a6"), (0.72, "#c9d4e1"), (1, "#f7f9fc")],
    "error": [(0, "#ffd0d0"), (0.45, "#ff5d6c"), (0.75, "#a3182c"), (1, "#ff8f9a")],
    "external": [(0, "#fff3d0"), (0.45, "#ffc24d"), (0.75, "#a86a12"), (1, "#ffd98a")],
}

FRAMES = {"loading": 16, "busy": 20}
FRAME_MS = {"loading": 110, "busy": 90}


def spark(cx, cy, r):
    k = r * 0.18
    return SPARK.format(x=cx, y=cy, y0=cy - r, y1=cy + r, x0=cx - r, x1=cx + r,
                        a1=cy - k, a2=cy + k, b0=cx + k, c0=cx - k)


def gradient(gid, stops):
    s = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
    return (f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="18" y1="18" x2="48" y2="56">'
            f'{s}</linearGradient>')


def svg(state, size, frame=0):
    """state: off, loading, ready, busy, error, external. frame: animation step for loading and busy."""
    n = FRAMES.get(state, 1)
    t = (frame % n) / n
    defs = [gradient(k, v) for k, v in FILLS.items()]
    body = []
    if state == "busy":
        a = 0.35 + 0.45 * (0.5 - 0.5 * math.cos(2 * math.pi * t))
        defs.append('<filter id="aura" x="-50%" y="-50%" width="200%" height="200%">'
                    '<feGaussianBlur stdDeviation="4"/></filter>')
        body.append(f'<g {TILT}><path d="{DROP}" fill="#5ec8ff" opacity="{a:.2f}" filter="url(#aura)"/></g>')
    if state == "off":
        body.append(f'<g {TILT}><path d="{DROP}" fill="#9aa4b1" fill-opacity="0.18" stroke="#9aa4b1" '
                    f'stroke-width="3.2" stroke-linejoin="round"/></g>')
    elif state == "loading":
        level = 58 - 54 * t                                   # the mirror rises like a liquid, then starts again
        defs.append(f'<clipPath id="level"><rect x="0" y="{level:.1f}" width="64" height="64"/></clipPath>')
        body.append(f'<g {TILT}><path d="{DROP}" fill="#9aa4b1" fill-opacity="0.18"/></g>')
        body.append(f'<g clip-path="url(#level)"><g {TILT}><path d="{DROP}" fill="url(#chrome)"/></g></g>')
        body.append(f'<g {TILT}><path d="{DROP}" fill="none" stroke="#c8d2de" stroke-width="2.6" '
                    f'stroke-linejoin="round"/></g>')
    else:
        fill = {"error": "error", "external": "external"}.get(state, "chrome")
        body.append(f'<g {TILT}><path d="{DROP}" fill="url(#{fill})" stroke="#11151b" stroke-opacity="0.55" '
                    f'stroke-width="1.6" stroke-linejoin="round"/>'
                    f'<path d="{spark(25, 36, 6.5)}" fill="#ffffff"/></g>')
    if state == "error":
        body.append('<g><circle cx="49" cy="49" r="11" fill="#d7263d" stroke="#11151b" stroke-width="1.5"/>'
                    '<rect x="47.3" y="41.5" width="3.4" height="9" rx="1.5" fill="#fff"/>'
                    '<circle cx="49" cy="54.7" r="1.9" fill="#fff"/></g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 64 64">'
            f'<defs>{"".join(defs)}</defs>{"".join(body)}</svg>')


def pixbuf(state, size, frame=0):
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.write(svg(state, size, frame).encode())
    loader.close()
    return loader.get_pixbuf()


def argb(state, size, frame=0):
    """(width, height, ARGB32 bytes in network byte order) for the StatusNotifierItem IconPixmap property."""
    pb = pixbuf(state, size, frame)
    w, h, rs = pb.get_width(), pb.get_height(), pb.get_rowstride()
    src = pb.get_pixels()
    if rs != w * 4:
        src = b"".join(src[y * rs:y * rs + w * 4] for y in range(h))
    out = bytearray(len(src))
    out[0::4], out[1::4], out[2::4], out[3::4] = src[3::4], src[0::4], src[1::4], src[2::4]
    return (w, h, bytes(out))


SIZES = (22, 32, 48, 64)
_cache = {}


def pixmap_variant(icons):
    """The IconPixmap value (a(iiay)) built straight from the bytes. GLib.Variant("a(iiay)", icons) converts them one
    at a time: ~100 ms for the four sizes, which at one frame every few hundred ms keeps a core busy."""
    ay = GLib.VariantType.new("ay")
    return GLib.Variant.new_array(GLib.VariantType.new("(iiay)"), [
        GLib.Variant.new_tuple(GLib.Variant.new_int32(w), GLib.Variant.new_int32(h),
                               GLib.Variant.new_from_bytes(ay, GLib.Bytes.new(data), True))
        for w, h, data in icons])


def tray_frames(state):
    """Every animation frame of a state, as IconPixmap values ready for D-Bus (one per frame, all sizes in each)."""
    if state not in _cache:
        _cache[state] = [pixmap_variant([argb(state, s, f) for s in SIZES]) for f in range(FRAMES.get(state, 1))]
    return _cache[state]
