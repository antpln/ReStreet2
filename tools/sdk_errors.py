"""What the SDK says when a modder's file or option is wrong: which file, which field, what was expected. No NumPy or Pillow here."""
from __future__ import annotations

import difflib
import json
import subprocess
from pathlib import Path


def nearest(word, choices) -> str:
    """', did you mean ...?' for a likely typo of one of the choices, else nothing."""
    names = {str(c).casefold(): str(c) for c in choices}
    close = difflib.get_close_matches(str(word).casefold(), list(names), 1, 0.6)
    return f", did you mean {names[close[0]]!r}?" if close else ""


def unknown(word, choices) -> str:
    """The same, with the whole list."""
    names = [str(c) for c in choices]
    shown = ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
    return f"{nearest(word, names)} (available: {shown or 'none'})"


def parse_json(raw: bytes, label):
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError as e:
        raise ValueError(f"{label}: not UTF-8 text (byte {e.start}), save it as UTF-8") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{label}: not valid JSON at line {e.lineno}, column {e.colno}: {e.msg}") from e


def read_json(path, label=None):
    return parse_json(path.read_bytes(), label or path)


def missing_package(error: BaseException):
    """'NumPy' or 'Pillow' when that is what an import did not find. Any other failed import is a bug, not a missing package."""
    name = (getattr(error, "name", None) or "").split(".")[0] if isinstance(error, ModuleNotFoundError) else ""
    return {"numpy": "NumPy", "PIL": "Pillow"}.get(name)


def explain(error: BaseException) -> str:
    """One line for whatever stopped a command."""
    if package := missing_package(error):
        return (f"this needs the Python package {package}. Run ./restreet with the Python that has it, or install both packages: "
                "python3 -m pip install numpy pillow")
    if isinstance(error, OSError) and error.filename is not None and error.strerror:
        return f"{error.filename}: {error.strerror}"
    if isinstance(error, subprocess.CalledProcessError) and isinstance(error.cmd, (list, tuple)):
        words = [str(word) for word in error.cmd]
        tool = next((word for word in words if word.endswith(".py")), words[0])
        return f"{Path(tool).name} failed (exit {error.returncode}), its message is above"
    if isinstance(error, (ValueError, SystemExit)):
        return str(error)
    # A bare KeyError says only 'name': keep its type, so that a report of it means something.
    return f"{type(error).__name__}: {error}"
