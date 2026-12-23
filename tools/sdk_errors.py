"""What the SDK says when a modder's file or option is wrong: which file, which field, what was expected. No NumPy or Pillow here."""
from __future__ import annotations

import difflib
import json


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
