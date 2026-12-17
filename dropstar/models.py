"""The GGUF models ds4 can load: found in <ds4_dir>/gguf, <ds4_dir> and the configured model_dirs."""
import glob
import os
import re

GIB = 1024 ** 3

# file name: (display name, GiB that stay resident in GPU memory without context buffers), from ds4's
# download_model.sh and docs; None = unknown
KNOWN = {
    "Qwen4-35B-A3B-Q4_K-Routed-BF16.gguf": ("Qwen4 35B-A3B · Q4", 22.7),
    "Qwen4-35B-A3B-BF16.gguf": ("Qwen4 35B-A3B · BF16", 67.8),
    "Qwen3.8-Flash-Next-Q2.gguf": ("Qwen3.8 Flash Next · Q2", 41.7),
    "Qwen3.8-Flash-Next-Q4.gguf": ("Qwen3.8 Flash Next · Q4", 69.7),
    "DeepSeek-V4.1-Flash-1214-IQ2_XXS-Q2_K-imatrix.gguf": ("DeepSeek V4.1 Flash · Q2", 152),
    "DeepSeek-V4.1-Flash-Q4.gguf": ("DeepSeek V4.1 Flash · Q4", 294),
    "DeepSeek-V4-Flash-IQ2XXS-w2Q2K-AProjQ8-SExpQ8-OutQ8-chat-v2-imatrix-0731.gguf": ("DeepSeek V4 Flash · Q2", 81),
    "DeepSeek-V4-Flash-Q4KExperts-F16HC-F16Compressor-F16Indexer-Q8Attn-Q8Shared-Q8Out-chat-v2-imatrix-0731.gguf":
        ("DeepSeek V4 Flash · Q4", None),
    "DeepSeek-V4-Flash-MXFP4Experts-F16HC-F16Compressor-F16Indexer-Q8Attn-Q8Shared-Q8Out-chat-v2-mxfp4-0731.gguf":
        ("DeepSeek V4 Flash · MXFP4", None),
    "DeepSeek-V4-Pro-IQ2XXS-w2Q2K-AProjQ8-SExpQ8-OutQ8-Instruct-imatrix-0813.gguf": ("DeepSeek V4 Pro · Q2", None),
    "GLM-5.3-Flash-Q2.gguf": ("GLM 5.3 Flash · Q2", None),
    "GLM-5.3-Flash-Q4_K.gguf": ("GLM 5.3 Flash · Q4", None),
    "GLM-5.3-Flash-FP8.gguf": ("GLM 5.3 Flash · FP8", None),
}

# vision encoders, DSpark/MTP support files and split parts are not models of their own
MIN_SIZE = 8 * GIB
SKIP = re.compile(r"-000(0[2-9]|[1-9]\d)-of-|Layers00-30|Layers-31-output|mmproj|Encoder|support", re.I)


class Model:
    __slots__ = ("path", "name", "size", "resident")

    def __init__(self, path, name, size, resident):
        self.path, self.name, self.size, self.resident = path, name, size, resident

    def __repr__(self):
        return f"Model({self.name!r}, {self.path!r})"


def pretty(file_name):
    stem = file_name[:-5] if file_name.endswith(".gguf") else file_name
    return stem.replace("_", " ").replace("-", " ")


def scan(ds4_dir, extra_dirs=()):
    dirs = ([os.path.join(ds4_dir, "gguf"), ds4_dir] if ds4_dir else []) + [os.path.expanduser(d) for d in extra_dirs]
    seen, found = set(), []
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, "*.gguf"))):
            real = os.path.realpath(p)                      # ds4flash.gguf is a link to one of the others
            if real in seen:
                continue
            seen.add(real)
            base = os.path.basename(real)
            try:
                size = os.path.getsize(real)
            except OSError:
                continue
            if size < MIN_SIZE or SKIP.search(base):
                continue
            name, resident = KNOWN.get(base, (None, None))
            found.append(Model(real, name or pretty(base), size, resident))
    return found


def default_model(ds4_dir, models):
    link = os.path.join(ds4_dir, "ds4flash.gguf") if ds4_dir else None
    if link and os.path.exists(link):
        real = os.path.realpath(link)
        for m in models:
            if m.path == real:
                return m
    return models[0] if models else None
