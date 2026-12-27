#!/usr/bin/env python3
"""A whole menu movie (EA APT: a .apt file and its .const file) as Python objects, and back.

  m = read(apt, const)      every frame, clip, text, picture and action of the movie
  apt, const = write(m)     the files again: pointers, sizes and branch offsets are worked out here
  describe(m)               the movie as plain data (dicts, lists, numbers, strings), with its actions disassembled

Nothing in a movie points at bytes: characters are named by their number in `movie.characters`, and an instruction that goes somewhere
holds the instruction it goes to. So anything can be put in, taken out or changed, and write() lays the files out anew. A movie that is
read and written describes the same (tests/test_aptfile.py, and `./restreet sdk menu verify` for every movie of the player's disc).

Facts about the format, all shown by reading the 289 movies of the PAL disc with no byte left unexplained (2026-12-24):
- Little-endian; every pointer is a byte offset in the .apt file. The .const file names the movie's offset at 0x14 and has a table of
  constants (type, value) from 0x20: type 1 is a string, type 4 a register number.
- Instructions are one byte, then for some an operand. Operands that carry words are aligned to 4 in the file.
- The game turns pointers and constant numbers into addresses in place when it loads a movie, so no two structures may share a table.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

SIGNATURE = 0x09876543
HEAD, CONST_HEAD = b"Apt Data:7\x1a\0", b"Apt constant file\x1a\0\0"
FUNCTION_TAIL = (0x98765432, 0x12345678)  # after each function's size
STRING_CONSTANT, REGISTER_CONSTANT = 1, 4

# opcode: (name, operand). Operands: "" none; b/h/f/i a byte, 16-bit, float or 32-bit number put right after the opcode; and aligned to 4:
# W a word, S a string, > a place to go to, T a table of constant numbers, 1/2 a function, U two strings.
OPS = {
    0x00: ("end", ""), 0x04: ("next_frame", ""), 0x05: ("previous_frame", ""), 0x06: ("play", ""), 0x07: ("stop", ""),
    0x08: ("toggle_quality", ""), 0x09: ("stop_sounds", ""), 0x0A: ("add_numbers", ""), 0x0B: ("subtract", ""), 0x0C: ("multiply", ""),
    0x0D: ("divide", ""), 0x0E: ("equals_numbers", ""), 0x0F: ("less_numbers", ""), 0x10: ("and", ""), 0x11: ("or", ""), 0x12: ("not", ""),
    0x13: ("string_equals", ""), 0x14: ("string_length", ""), 0x15: ("substring", ""), 0x17: ("pop", ""), 0x18: ("to_integer", ""),
    0x1C: ("get_variable", ""), 0x1D: ("set_variable", ""), 0x20: ("set_target_expression", ""), 0x21: ("concat", ""),
    0x22: ("get_property", ""), 0x23: ("set_property", ""), 0x24: ("clone_sprite", ""), 0x25: ("remove_sprite", ""), 0x26: ("trace", ""),
    0x27: ("start_drag", ""), 0x28: ("stop_drag", ""), 0x29: ("string_less", ""), 0x2A: ("throw", ""), 0x2B: ("cast", ""),
    0x2C: ("implements", ""), 0x30: ("random", ""), 0x32: ("ord", ""), 0x33: ("chr", ""), 0x34: ("get_time", ""), 0x3A: ("delete", ""),
    0x3B: ("delete_variable", ""), 0x3C: ("define_local", ""), 0x3D: ("call_function", ""), 0x3E: ("return", ""), 0x3F: ("modulo", ""),
    0x40: ("new_object", ""), 0x41: ("declare_local", ""), 0x42: ("init_array", ""), 0x43: ("init_object", ""), 0x44: ("type_of", ""),
    0x45: ("target_path", ""), 0x46: ("enumerate", ""), 0x47: ("add", ""), 0x48: ("less", ""), 0x49: ("equals", ""), 0x4A: ("to_number", ""),
    0x4B: ("to_string", ""), 0x4C: ("duplicate", ""), 0x4D: ("swap", ""), 0x4E: ("get_member", ""), 0x4F: ("set_member", ""),
    0x50: ("increment", ""), 0x51: ("decrement", ""), 0x52: ("call_method", ""), 0x53: ("new_method", ""), 0x54: ("instance_of", ""),
    0x55: ("enumerate_object", ""), 0x59: ("push_zero", ""), 0x5A: ("push_one", ""), 0x5B: ("call_function_pop", ""),
    0x5C: ("call_function_value", ""), 0x5D: ("call_method_pop", ""), 0x60: ("bit_and", ""), 0x61: ("bit_or", ""), 0x62: ("bit_xor", ""),
    0x63: ("shift_left", ""), 0x64: ("shift_right", ""), 0x65: ("shift_right_unsigned", ""), 0x66: ("strict_equals", ""),
    0x67: ("greater", ""), 0x68: ("string_greater", ""), 0x69: ("extends", ""), 0x70: ("push_this", ""), 0x71: ("push_global", ""),
    0x72: ("zero_variable", ""), 0x73: ("push_true", ""), 0x74: ("push_false", ""), 0x75: ("push_null", ""), 0x76: ("push_undefined", ""),
    0x81: ("goto_frame", "W"), 0x83: ("get_url", "U"), 0x87: ("set_register", "W"), 0x88: ("constants", "T"), 0x8B: ("set_target", "S"),
    0x8C: ("goto_label", "S"), 0x8E: ("function2", "2"), 0x94: ("with", ">"), 0x96: ("push", "T"), 0x99: ("branch", ">"),
    0x9A: ("command", ""), 0x9B: ("function", "1"), 0x9D: ("branch_if_true", ">"), 0x9E: ("call_frame", ""), 0x9F: ("goto_expression", "W"),
    0xA1: ("push_string", "S"), 0xA2: ("push_constant", "b"), 0xA3: ("push_constant_wide", "h"), 0xA4: ("get_string_variable", "S"),
    0xA5: ("get_string_member", "S"), 0xA6: ("set_string_variable", "S"), 0xA7: ("set_string_member", "S"),
    0xAE: ("get_named_variable", "b"), 0xAF: ("get_named_member", "b"), 0xB0: ("call_named_function_pop", "b"),
    0xB1: ("call_named_function", "b"), 0xB2: ("call_named_method_pop", "b"), 0xB3: ("call_named_method", "b"), 0xB4: ("push_float", "f"),
    0xB5: ("push_byte", "b"), 0xB6: ("push_short", "h"), 0xB7: ("push_long", "i"), 0xB8: ("branch_if_false", ">"), 0xB9: ("push_register", "b"),
}
CODES = {name: code for code, (name, _) in OPS.items()}
NAMES_A_CONSTANT = {0xA2, 0xA3, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}  # the operand is a place in the pool the last "constants" set
NUMBERS = {"b": ("<B", 1), "h": ("<H", 2), "f": ("<f", 4), "i": ("<i", 4)}
WORD_COUNT = {"W": 1, "S": 1, ">": 1, "T": 2, "U": 2, "1": 6, "2": 7}


class AptError(ValueError):
    """The files are not a menu movie this library reads."""


@dataclass(eq=False)
class Ins:
    """One instruction. value: its number, string, pair of strings or list of constant numbers. to: the Ins a branch goes to, or the first
    one after a function's body. A function has name, params ([name] or [(register, name)]) and, for function2, flags."""
    op: int
    value: object = None
    to: "Ins | None" = None
    params: list = field(default_factory=list)
    flags: int = 0

    @property
    def name(self): return OPS[self.op][0]


@dataclass(eq=False)
class Action:
    code: list


@dataclass(eq=False)
class InitAction:
    sprite: int
    code: list


@dataclass(eq=False)
class Label:
    name: str
    frame: int
    flags: int = 0x70000


@dataclass(eq=False)
class ClipAction:
    flags: int
    key: int
    code: list


@dataclass(eq=False)
class Place:
    """Puts a character at a depth, or changes the one that is there. flags: bit 0 it moves what is there, 1 it names a character,
    2 position, 3 colour, 4 ratio, 5 name, 6 clip depth, 7 clip actions."""
    MOVE, CHARACTER, MATRIX, COLOUR, RATIO, NAME, CLIP_DEPTH, ACTIONS = (1 << k for k in range(8))
    flags: int
    depth: int
    character: int = -1
    matrix: tuple = (1.0, 0.0, 0.0, 1.0)
    x: float = 0.0
    y: float = 0.0
    colour: int = 0xFFFFFFFF
    add_colour: int = 0
    ratio: float = 0.0
    name: str | None = None
    clip_depth: int = -1
    actions: list | None = None


@dataclass(eq=False)
class Remove:
    depth: int


@dataclass(eq=False)
class Background:
    colour: int


@dataclass(eq=False)
class Shape:
    bounds: tuple
    geometry: int


@dataclass(eq=False)
class EditText:
    bounds: tuple
    font: int
    align: int      # 0 left, 1 right, 2 centre
    colour: int
    height: float
    read_only: int
    multiline: int
    word_wrap: int
    text: str | None
    variable: str | None


@dataclass(eq=False)
class Font:
    name: str
    glyphs: list


@dataclass(eq=False)
class Sprite:
    frames: list  # of lists of items


@dataclass(eq=False)
class Image:
    texture: int


@dataclass(eq=False)
class TextRun:
    font: int
    colour: tuple  # four numbers added, four multiplied: red, green, blue, alpha
    x: float
    y: float
    height: float
    glyphs: list   # (glyph, advance)


@dataclass(eq=False)
class StaticText:
    bounds: tuple
    matrix: tuple
    x: float
    y: float
    runs: list


@dataclass(eq=False)
class Movie:
    width: int
    height: int
    frame_ms: int
    frames: list
    characters: list  # characters[0] is None: the movie itself; an imported character is None too
    imports: list     # [movie, name, character]
    exports: list     # [name, character]
    constants: list   # (type, value)

    def constant(self, value, kind=STRING_CONSTANT) -> int:
        """The number of a constant, added if the movie does not have it."""
        want = (kind, value)
        for i, c in enumerate(self.constants):
            if c == want: return i
        self.constants.append(want)
        return len(self.constants) - 1

    def clips(self):
        """(name, frames) of the movie and each of its sprites."""
        yield 0, self.frames
        for i, c in enumerate(self.characters):
            if isinstance(c, Sprite): yield i, c.frames

    def items(self):
        for _, frames in self.clips():
            for f in frames: yield from f

    def streams(self):
        """Every list of instructions."""
        for i in self.items():
            if isinstance(i, (Action, InitAction)): yield i.code
            elif isinstance(i, Place):
                for a in i.actions or (): yield a.code


# -- reading -------------------------------------------------------------------------------------------------------------------------

class _Reader:
    LIMIT = 1 << 20  # of anything counted: a damaged file must not make this build millions of objects

    def __init__(self, apt: bytes, const: bytes):
        self.b = apt
        if apt[:len(HEAD)] != HEAD: raise AptError("not a menu movie (.apt)")
        if const[:len(CONST_HEAD)] != CONST_HEAD: raise AptError("not a movie's constants (.const)")
        self.budget = 4 * len(apt) + 1024
        try:
            self.movie = self.read(const)
        except (struct.error, IndexError, UnicodeError, RecursionError) as e:
            raise AptError(f"the movie is damaged: {e}") from None

    def spend(self, n):
        self.budget -= n
        if self.budget < 0: raise AptError("the movie is damaged: its tables overlap")

    def words(self, at, n):
        if at < 0 or at + 4 * n > len(self.b): raise AptError(f"the movie is damaged: a pointer leads to {at:#x}, past its end")
        self.spend(n)
        return struct.unpack_from(f"<{n}I", self.b, at)

    def u(self, at): return self.words(at, 1)[0]

    def floats(self, at, n):
        self.words(at, n)
        return struct.unpack_from(f"<{n}f", self.b, at)

    def string(self, at):
        if not at: return None
        end = self.b.find(b"\0", at)
        if at >= len(self.b) or end < 0: raise AptError(f"the movie is damaged: a string leads to {at:#x}, past its end")
        self.spend(end - at)
        return self.b[at:end].decode("latin-1")

    def read(self, const):
        at, n, table = struct.unpack_from("<3I", const, len(CONST_HEAD))
        constants = []
        if table + 8 * n > len(const): raise AptError("the constants are damaged")
        for k in range(n):
            kind, v = struct.unpack_from("<2I", const, table + 8 * k)
            if kind == STRING_CONSTANT:
                end = const.find(b"\0", v)
                if end < 0 or v >= len(const): raise AptError("the constants are damaged")
                v = const[v:end].decode("latin-1")
            constants.append((kind, v))
        self.constants = constants
        w = self.words(at, 15)
        if w[0] != 9 or w[1] != SIGNATURE: raise AptError("the constants do not lead to a movie")
        if w[4]: raise AptError("the movie has a part this library does not know")
        chars = self.words(w[6], w[5]) if w[5] else ()
        return Movie(w[7], w[8], w[9], self.frames(w[2], w[3]), [None if k == 0 or not c else self.character(c) for k, c in enumerate(chars)],
                     [self.imported(w[11] + 16 * k) for k in range(self.count(w[10]))],
                     [[self.string(self.u(w[13] + 8 * k)), self.u(w[13] + 8 * k + 4)] for k in range(self.count(w[12]))], constants)

    def count(self, n):
        if n > self.LIMIT: raise AptError("the movie is damaged: a count is far too large")
        return n

    def imported(self, at):
        movie, name, character, _ = self.words(at, 4)
        return [self.string(movie), self.string(name), character]

    def frames(self, n, at):
        out = []
        for k in range(self.count(n)):
            count, table = self.words(at + 8 * k, 2)
            out.append([self.item(p) for p in (self.words(table, count) if count else ())])
        return out

    def item(self, at):
        kind = self.u(at)
        if kind == 1: return Action(self.code(self.u(at + 4)))
        if kind == 2:
            name, flags, frame = self.words(at + 4, 3)
            return Label(self.string(name), frame, flags)
        if kind == 3:
            flags, depth, character = self.words(at + 4, 3)
            f = self.floats(at + 16, 6)
            colour, add = self.words(at + 40, 2)
            ratio, = self.floats(at + 48, 1)
            name, clip, acts = self.words(at + 52, 3)
            actions = None
            if acts:
                n, table = self.words(acts, 2)
                actions = []
                for k in range(self.count(n)):
                    af, key, code = self.words(table + 12 * k, 3)
                    actions.append(ClipAction(af, key, self.code(code)))
            return Place(flags, depth, character - (character >> 31 << 32), f[:4], f[4], f[5], colour, add, ratio, self.string(name),
                         clip - (clip >> 31 << 32), actions)
        if kind == 4: return Remove(self.u(at + 4))
        if kind == 5: return Background(self.u(at + 4))
        if kind == 8:
            sprite, code = self.words(at + 4, 2)
            return InitAction(sprite, self.code(code))
        raise AptError(f"unknown item of a frame: {kind}")

    def character(self, at):
        kind, sign = self.words(at, 2)
        if sign != SIGNATURE: raise AptError(f"the movie is damaged: no character at {at:#x}")
        if kind == 1: return Shape(self.floats(at + 8, 4), self.u(at + 24))
        if kind == 2:
            bounds = self.floats(at + 8, 4)
            font, align, colour = self.words(at + 24, 3)
            height, = self.floats(at + 36, 1)
            ro, multi, wrap, text, var = self.words(at + 40, 5)
            return EditText(bounds, font, align, colour, height, ro, multi, wrap, self.string(text), self.string(var))
        if kind == 3:
            name, n, glyphs = self.words(at + 8, 3)
            return Font(self.string(name), list(self.words(glyphs, n)) if n else [])
        if kind == 5:
            n, frames, zero = self.words(at + 8, 3)
            if zero: raise AptError("a clip has a part this library does not know")
            return Sprite(self.frames(n, frames))
        if kind == 7: return Image(self.u(at + 8))
        if kind == 10:
            f = self.floats(at + 8, 10)
            n, table = self.words(at + 48, 2)
            runs = []
            for k in range(self.count(n)):
                r = table + 56 * k
                g = self.floats(r + 4, 11)
                m, glyphs = self.words(r + 48, 2)
                flat = self.words(glyphs, m) if m else ()
                runs.append(TextRun(self.u(r), g[:8], g[8], g[9], g[10], [(v & 0xFFFF, v >> 16) for v in flat]))
            return StaticText(f[:4], f[4:8], f[8], f[9], runs)
        raise AptError(f"unknown character: {kind}")

    def code(self, start):
        b, at, furthest = self.b, start, start
        out, where, goes = [], {}, []
        while True:
            if at >= len(b): raise AptError("the movie is damaged: an action runs past the end")
            op = b[at]
            if op not in OPS: raise AptError(f"unknown instruction {op:#x} at {at:#x}")
            self.spend(1)
            kind = OPS[op][1]
            i = Ins(op)
            where[at] = i
            out.append(i)
            arg = at + 1
            if kind in NUMBERS:
                fmt, size = NUMBERS[kind]
                i.value, = struct.unpack_from(fmt, b, arg)
                end = arg + size
            elif kind:
                arg += -arg % 4
                w = self.words(arg, WORD_COUNT[kind])
                end = arg + 4 * len(w)
                to = None
                if kind == "W": i.value = w[0]
                elif kind == "S": i.value = self.string(w[0])
                elif kind == "U": i.value = (self.string(w[0]), self.string(w[1]))
                elif kind == ">": to = end + w[0] - (w[0] >> 31 << 32)
                elif kind == "T":
                    i.value = list(self.words(w[1], w[0])) if w[0] else []
                    if any(v >= len(self.constants) for v in i.value): raise AptError("the movie is damaged: it names a constant it does not have")
                elif kind == "1":
                    i.value, to = self.string(w[0]), end + w[3]
                    i.params = [self.string(p) or "" for p in (self.words(w[2], w[1]) if w[1] else ())]
                else:
                    i.value, i.flags, to = self.string(w[0]), w[2], end + w[4]
                    flat = self.words(w[3], 2 * w[1]) if w[1] else ()
                    i.params = [(r, self.string(s) or "") for r, s in zip(flat[::2], flat[1::2])]
                if to is not None:
                    goes.append((i, to))
                    furthest = max(furthest, to)
            else: end = arg
            at = end
            if op == 0 and at > furthest: break
        for i, to in goes:
            if to not in where: raise AptError(f"the movie is damaged: a branch goes to {to:#x}, between instructions")
            i.to = where[to]
        return out


def read(apt: bytes, const: bytes) -> Movie:
    return _Reader(bytes(apt), bytes(const)).movie


# -- writing -------------------------------------------------------------------------------------------------------------------------

class _Writer:
    def __init__(self, movie: Movie):
        self.m, self.b, self.later = movie, bytearray(HEAD), []

    def reserve(self, size, align=4) -> int:
        self.b += bytes(-len(self.b) % align)
        at = len(self.b)
        self.b += bytes(size)
        return at

    def put(self, at, *words): struct.pack_into(f"<{len(words)}I", self.b, at, *(w & 0xFFFFFFFF for w in words))
    def put_floats(self, at, *v): struct.pack_into(f"<{len(v)}f", self.b, at, *v)

    def string(self, at, s):
        """The word at `at` points to this string (0: none), which goes in later, after the structures."""
        if s is None: self.put(at, 0)
        else: self.later.append(lambda: self.put(at, self.text(s)))

    def text(self, s):
        data = s.encode("latin-1")
        if b"\0" in data: raise AptError(f"a text cannot hold a zero byte: {s!r}")
        at = self.reserve(len(data) + 1)
        self.b[at:at + len(data)] = data
        return at

    def flush(self):
        while self.later:
            now, self.later = self.later, []
            for f in now: f()

    def write(self):
        m = self.m
        at = self.reserve(16 * len(m.imports))
        imports = at
        for k, (movie, name, character) in enumerate(m.imports):
            self.string(at + 16 * k, movie); self.string(at + 16 * k + 4, name); self.put(at + 16 * k + 8, character, 0)
        self.flush()
        at = self.reserve(8 * len(m.exports))
        exports = at
        for k, (name, character) in enumerate(m.exports):
            self.string(at + 8 * k, name); self.put(at + 8 * k + 4, character)
        self.flush()
        chars = self.reserve(4 * len(m.characters))
        movie = self.reserve(60)
        self.put(movie, 9, SIGNATURE, len(m.frames), 0, 0, len(m.characters), chars, m.width, m.height, m.frame_ms,
                 len(m.imports), imports, len(m.exports), exports, 0)
        self.put(chars, movie)
        self.frames(movie + 12, m.frames)
        for k, c in enumerate(m.characters):
            if c is not None: self.put(chars + 4 * k, self.character(c))
        self.flush()
        return bytes(self.b), self.const(movie)

    def const(self, movie):
        table = len(CONST_HEAD) + 12
        out = bytearray(CONST_HEAD + struct.pack("<3I", movie, len(self.m.constants), table) + bytes(8 * len(self.m.constants)))
        for k, (kind, v) in enumerate(self.m.constants):
            at = v
            if kind == STRING_CONSTANT:
                out += bytes(-len(out) % 4)
                at = len(out)
                out += v.encode("latin-1") + b"\0"
            struct.pack_into("<2I", out, table + 8 * k, kind, at)
        return bytes(out)

    def frames(self, slot, frames):
        if not frames: return
        def go():
            at = self.reserve(8 * len(frames))
            self.put(slot, at)
            for k, items in enumerate(frames):
                self.put(at + 8 * k, len(items), 0)
                if items: self.later.append(lambda s=at + 8 * k + 4, i=items: self.items(s, i))
        self.later.append(go)

    def items(self, slot, items):
        at = self.reserve(4 * len(items))
        self.put(slot, at)
        for k, i in enumerate(items): self.later.append(lambda s=at + 4 * k, i=i: self.put(s, self.item(i)))

    def item(self, i):
        if isinstance(i, Action):
            at = self.reserve(8); self.put(at, 1); self.code(at + 4, i.code)
        elif isinstance(i, InitAction):
            at = self.reserve(12); self.put(at, 8, i.sprite); self.code(at + 8, i.code)
        elif isinstance(i, Label):
            at = self.reserve(16); self.put(at, 2, 0, i.flags, i.frame); self.string(at + 4, i.name)
        elif isinstance(i, Remove):
            at = self.reserve(8); self.put(at, 4, i.depth)
        elif isinstance(i, Background):
            at = self.reserve(8); self.put(at, 5, i.colour)
        elif isinstance(i, Place):
            at = self.reserve(64)
            self.put(at, 3, i.flags, i.depth, i.character)
            self.put_floats(at + 16, *i.matrix, i.x, i.y)
            self.put(at + 40, i.colour, i.add_colour)
            self.put_floats(at + 48, i.ratio)
            self.string(at + 52, i.name)
            self.put(at + 56, i.clip_depth, 0)
            if i.actions is not None: self.later.append(lambda: self.clip_actions(at + 60, i.actions))
        else: raise AptError(f"not an item of a frame: {i!r}")
        return at

    def clip_actions(self, slot, actions):
        at = self.reserve(8)
        self.put(slot, at)
        self.put(at, len(actions))
        def table():
            t = self.reserve(12 * len(actions))
            self.put(at + 4, t)
            for k, a in enumerate(actions):
                self.put(t + 12 * k, a.flags, a.key)
                self.code(t + 12 * k + 8, a.code)
        self.later.append(table)

    def character(self, c):
        if isinstance(c, Shape):
            at = self.reserve(28); self.put(at, 1, SIGNATURE); self.put_floats(at + 8, *c.bounds); self.put(at + 24, c.geometry)
        elif isinstance(c, EditText):
            at = self.reserve(60)
            self.put(at, 2, SIGNATURE); self.put_floats(at + 8, *c.bounds); self.put(at + 24, c.font, c.align, c.colour)
            self.put_floats(at + 36, c.height); self.put(at + 40, c.read_only, c.multiline, c.word_wrap)
            self.string(at + 52, c.text); self.string(at + 56, c.variable)
        elif isinstance(c, Font):
            at = self.reserve(20); self.put(at, 3, SIGNATURE, 0, len(c.glyphs), 0); self.string(at + 8, c.name)
            if c.glyphs: self.later.append(lambda: self.words(at + 16, c.glyphs))
        elif isinstance(c, Sprite):
            at = self.reserve(20); self.put(at, 5, SIGNATURE, len(c.frames), 0, 0); self.frames(at + 12, c.frames)
        elif isinstance(c, Image):
            at = self.reserve(12); self.put(at, 7, SIGNATURE, c.texture)
        elif isinstance(c, StaticText):
            at = self.reserve(56); self.put(at, 10, SIGNATURE)
            self.put_floats(at + 8, *c.bounds, *c.matrix, c.x, c.y); self.put(at + 48, len(c.runs), 0)
            if c.runs: self.later.append(lambda: self.runs(at + 52, c.runs))
        else: raise AptError(f"not a character: {c!r}")
        return at

    def runs(self, slot, runs):
        at = self.reserve(56 * len(runs))
        self.put(slot, at)
        for k, r in enumerate(runs):
            q = at + 56 * k
            self.put(q, r.font); self.put_floats(q + 4, *r.colour, r.x, r.y, r.height); self.put(q + 48, len(r.glyphs), 0)
            if r.glyphs: self.later.append(lambda s=q + 52, g=r.glyphs: self.words(s, [a | b << 16 for a, b in g]))

    def words(self, slot, values):
        at = self.reserve(4 * len(values))
        self.put(at, *values)
        self.put(slot, at)

    def code(self, slot, code): self.later.append(lambda: self.put(slot, self.stream(code)))

    def stream(self, code):
        check_code(code, len(self.m.constants))
        start = self.reserve(0)
        where, ends, goes = {}, {}, []
        for i in code:
            where[id(i)] = len(self.b)
            self.b.append(i.op)
            kind = OPS[i.op][1]
            if kind in NUMBERS: self.b += struct.pack(NUMBERS[kind][0], i.value)
            elif kind:
                arg = self.reserve(4 * WORD_COUNT[kind])
                if kind == "W": self.put(arg, i.value)
                elif kind == "S": self.string(arg, i.value)
                elif kind == "U": self.string(arg, i.value[0]); self.string(arg + 4, i.value[1])
                elif kind == "T":
                    self.put(arg, len(i.value))
                    if i.value: self.later.append(lambda s=arg + 4, v=i.value: self.words(s, v))
                elif kind == ">": goes.append((i, arg))
                else:
                    self.string(arg, i.value)
                    two = kind == "2"
                    self.put(arg + 4, len(i.params), *([i.flags] if two else []))
                    size = arg + (16 if two else 12)
                    self.put(size + 4, *FUNCTION_TAIL)
                    goes.append((i, size))
                    self.later.append(lambda s=size - 4, p=i.params, two=two: self.params(s, p, two))
            ends[id(i)] = len(self.b)
        for i, at in goes: self.put(at, where[id(i.to)] - ends[id(i)])
        return start

    def params(self, slot, params, two):
        step = 8 if two else 4
        at = self.reserve(step * len(params))
        self.put(slot, at)
        for k, p in enumerate(params):
            if two: self.put(at + 8 * k, p[0]); self.string(at + 8 * k + 4, p[1])
            else: self.string(at + 4 * k, p)


def write(movie: Movie) -> tuple[bytes, bytes]:
    return _Writer(movie).write()


# -- actions -------------------------------------------------------------------------------------------------------------------------

def check_code(code, constants: int) -> None:
    """Refuse instructions the game could run off: every place to go is inside, functions nest, the last one ends the action."""
    place = {id(i): k for k, i in enumerate(code)}
    if len(place) != len(code): raise AptError("an instruction is in an action twice")
    if not code or code[-1].op != 0: raise AptError("an action must finish with `end`")
    open_until = []
    for k, i in enumerate(code):
        while open_until and open_until[-1] <= k: open_until.pop()
        if i.op not in OPS: raise AptError(f"unknown instruction {i.op}")
        kind = OPS[i.op][1]
        if kind in (">", "1", "2"):
            to = place.get(id(i.to))
            if to is None: raise AptError(f"`{i.name}` goes to an instruction that is not in its action")
            if kind != ">":
                if to <= k or open_until and to > open_until[-1]: raise AptError(f"the function {i.value or ''!r} does not fit in its action")
                open_until.append(to)
        elif kind == "T" and any(not 0 <= v < constants for v in i.value): raise AptError("an action names a constant the movie does not have")


def pools(movie: Movie, code):
    """(instruction, the constant it names or None) for each instruction of an action."""
    pool = []
    for i in code:
        if i.op == 0x88: pool = i.value
        kind, named = movie.constants[pool[i.value]] if i.op in NAMES_A_CONSTANT and i.value < len(pool) else (0, None)
        yield i, named if kind == STRING_CONSTANT else None


def disassemble(movie: Movie, code) -> list[str]:
    """One line an instruction; places that are gone to start with their label (`L3:`)."""
    labels = {}
    for i in code:
        if i.to is not None: labels.setdefault(id(i.to), None)
    n = 0
    for i in code:
        if id(i) in labels: labels[id(i)] = f"L{n}"; n += 1
    out = []
    for i, named in pools(movie, code):
        kind, text = OPS[i.op][1], i.name
        if named is not None: text += f" {named!r}"
        elif kind == "T": text += " " + ", ".join(f"r{v}" if t == REGISTER_CONSTANT else repr(v) for t, v in (movie.constants[k] for k in i.value))
        elif kind in ("1", "2"):
            p = ", ".join(p if kind == "1" else f"r{p[0]}={p[1]}" for p in i.params)
            text += f" {i.value or ''}({p})" + (f" flags={i.flags:#x}" if kind == "2" else "") + f" until {labels[id(i.to)]}"
        elif kind == ">": text += f" {labels[id(i.to)]}"
        elif kind: text += f" {i.value!r}"
        out.append((f"{labels[id(i)]}: " if id(i) in labels else "") + text)
    return out


# -- as plain data -------------------------------------------------------------------------------------------------------------------

def colour(v: int) -> str: return f"#{v & 0xFF:02x}{v >> 8 & 0xFF:02x}{v >> 16 & 0xFF:02x}{v >> 24:02x}"


def _item(m, i):
    if isinstance(i, Action): return {"do": "action", "code": disassemble(m, i.code)}
    if isinstance(i, InitAction): return {"do": "init", "sprite": i.sprite, "code": disassemble(m, i.code)}
    if isinstance(i, Label): return {"do": "label", "name": i.name, "frame": i.frame, "flags": i.flags}
    if isinstance(i, Remove): return {"do": "remove", "depth": i.depth}
    if isinstance(i, Background): return {"do": "background", "colour": colour(i.colour)}
    out = {"do": "place", "flags": i.flags, "depth": i.depth, "character": i.character, "x": i.x, "y": i.y, "matrix": list(i.matrix),
           "colour": colour(i.colour), "add_colour": colour(i.add_colour), "ratio": i.ratio, "name": i.name, "clip_depth": i.clip_depth}
    if i.actions is not None: out["actions"] = [{"flags": a.flags, "key": a.key, "code": disassemble(m, a.code)} for a in i.actions]
    return out


def _character(m, c):
    if c is None: return None
    if isinstance(c, Sprite): return {"kind": "sprite", "frames": [[_item(m, i) for i in f] for f in c.frames]}
    if isinstance(c, StaticText):
        return {"kind": "text", "bounds": list(c.bounds), "matrix": list(c.matrix), "x": c.x, "y": c.y,
                "runs": [{**vars(r), "colour": list(r.colour), "glyphs": [list(g) for g in r.glyphs]} for r in c.runs]}
    out = {"kind": {Shape: "shape", EditText: "field", Font: "font", Image: "image"}[type(c)], **vars(c)}
    if "bounds" in out: out["bounds"] = list(out["bounds"])
    if "colour" in out: out["colour"] = colour(out["colour"])
    return out


def describe(m: Movie) -> dict:
    return {"width": m.width, "height": m.height, "frame_ms": m.frame_ms, "imports": [list(i) for i in m.imports], "exports": [list(e) for e in m.exports],
            "frames": [[_item(m, i) for i in f] for f in m.frames], "characters": [_character(m, c) for c in m.characters]}
