"""Settings in ~/.config/dropstar/config.toml: read with tomllib, written back by a small writer when the menu
changes something. Keys Dropstar does not know are kept."""
import glob
import json
import os
import shutil
import tomllib

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "dropstar")
CONFIG = os.path.join(CONFIG_DIR, "config.toml")

# key: (default, comment written above it)
KEYS = {
    "ds4_dir": ("", "Folder of the ds4 checkout (with ds4-server and gguf/). Empty = look for it."),
    "model": ("", "GGUF to load. Empty = ds4flash.gguf, or the first model found."),
    "model_dirs": ([], "More folders to search for .gguf models, besides <ds4_dir>/gguf."),
    "ctx": (32768, "Context tokens (--ctx)."),
    "mtp": (True, "Model-embedded multi-token prediction (--mtp): faster generation."),
    "host": ("127.0.0.1", "Address the API listens on. 0.0.0.0 exposes it to the network."),
    "port": (8000, "API port."),
    "extra_args": ([], 'More ds4-server options, e.g. ["--power", "60"].'),
    "popup_position": ("auto", "Where the resources popup opens: auto, top-right, bottom-right, top-left, bottom-left."),
}


def load():
    conf = {k: v for k, (v, _c) in KEYS.items()}
    try:
        with open(CONFIG, "rb") as f:
            conf.update(tomllib.load(f))
    except FileNotFoundError:
        pass
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"dropstar: ignoring {CONFIG}: {e}")
    return conf


def _value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)      # a JSON string is a valid TOML basic string


def save(conf):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    lines = ["# Dropstar settings. The tray menu rewrites this file: edit it by hand while Dropstar is closed.", ""]
    for key, (_default, comment) in KEYS.items():
        lines += [f"# {comment}", f"{key} = {_value(conf.get(key, _default))}", ""]
    extra = [k for k in conf if k not in KEYS and isinstance(conf[k], (str, int, float, bool, list))]
    for key in extra:
        lines.append(f"{key} = {_value(conf[key])}")
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    os.replace(tmp, CONFIG)


def find_ds4_dir(configured=""):
    """The ds4 checkout: the configured one, $DS4_DIR, ds4-server in $PATH, or a folder called ds4 up to two
    levels below the home."""
    home = os.path.expanduser("~")
    candidates = [configured, os.environ.get("DS4_DIR", "")]
    exe = shutil.which("ds4-server")
    if exe:
        candidates.append(os.path.dirname(os.path.realpath(exe)))
    candidates.append(os.path.join(home, "ds4"))
    candidates += sorted(glob.glob(os.path.join(home, "*", "ds4")))
    candidates += sorted(glob.glob(os.path.join(home, "*", "*", "ds4")))
    for c in candidates:
        if c:
            c = os.path.expanduser(c)
            if os.access(os.path.join(c, "ds4-server"), os.X_OK):
                return os.path.realpath(c)
    return None
