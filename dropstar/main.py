"""Entry point. gtk4-layer-shell has to be loaded before libwayland-client, that is before GTK is imported."""
import ctypes
import sys

USAGE = """Usage: dropstar [--background] [--version]

  --background   start in the tray without opening the popup (used at login)

Running dropstar again while it is open shows or hides the resources popup."""


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0
    from . import __version__
    if "--version" in argv:
        print(f"Dropstar {__version__}")
        return 0
    background = "--background" in argv
    for lib in ("libgtk4-layer-shell.so.0", "libgtk4-layer-shell.so"):
        try:
            ctypes.CDLL(lib)
            break
        except OSError:
            continue
    from .app import App
    return App(background=background).run([argv[0]])


if __name__ == "__main__":
    sys.exit(main())
