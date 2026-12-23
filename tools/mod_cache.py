"""Local cache of converted assets. No executable serialization or writes into mods."""

import hashlib
import json
import os
import tempfile
from pathlib import Path


# The converters: a change to one of them makes every converted asset again (tools/install_state.py reports it as reconvert_mods).
MODULES = ("mod_content", "mod_camera", "mod_model", "eagl_model", "stadium_model", "disc_layer", "refpack", "ssh_pack", "ssh_decode", "rig", "mod_cache")


def fingerprint(folder=None):
    import PIL
    import numpy

    folder = Path(folder or Path(__file__).parent)
    h = hashlib.sha256(f"{PIL.__version__}:{numpy.__version__}".encode())
    for module in MODULES:
        h.update((folder / (module + ".py")).read_bytes())
    return h.digest()


STAMP = "converter"  # in the cache folder: the converters' fingerprint the last conversion used (tools/install_state.py compares it)


def record(root: Path, version: bytes) -> None:
    try:
        root.mkdir(parents=True, exist_ok=True)
        if not (root / STAMP).is_file() or (root / STAMP).read_text() != version.hex():
            tmp = root / (STAMP + ".tmp")
            tmp.write_text(version.hex())
            tmp.replace(root / STAMP)
    except OSError:
        pass


class Cache:
    """Key by converter, model, base data, and options. A miss or damaged entry always rebuilds."""

    def __init__(self, base):
        import paths

        self.root = None
        if base == (paths.HOME / "layers/play").resolve() and not os.getenv("RESTREET_NO_MOD_CACHE"):
            self.root = paths.HOME / "cache/mods"
        self.version = None
        self.hits = self.misses = 0

    def convert(self, inputs, build):
        if self.root is None:
            return build()
        if self.version is None:
            self.version = fingerprint()
            record(self.root, self.version)
        h = hashlib.sha256(self.version)
        for data in inputs:
            h.update(hashlib.sha256(data).digest())
        path = self.root / h.hexdigest()
        try:
            blob = path.read_bytes()
            if hashlib.sha256(blob[32:]).digest() == blob[:32]:
                header, payload = blob[32:].split(b"\n", 1)
                sizes, info = json.loads(header)
                out = {}
                pos = 0
                for name, length in sizes.items():
                    out[name] = payload[pos : pos + length]
                    pos += length
                self.hits += 1
                return out, info
        except (OSError, ValueError):
            pass
        self.misses += 1
        data, info = build()
        header = json.dumps([{k: len(v) for k, v in data.items()}, info]).encode()
        blob = header + b"\n" + b"".join(data.values())
        tmp = None
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
                tmp = Path(f.name)
                f.write(hashlib.sha256(blob).digest())
                f.write(blob)
            tmp.replace(path)
        except OSError:
            if tmp:
                tmp.unlink(missing_ok=True)
        return data, info
