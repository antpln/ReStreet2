#!/usr/bin/env python3
"""The actions of a menu movie as readable script, close to the ActionScript they were made from.

  lines = script(movie, code)      code: a list of instructions (aptfile.Ins)

It is for reading and searching: what cannot be put back into if, while and expressions is shown with `goto` and labels, never left
out. To change a movie, change its instructions (aptfile.py) or describe the change in a mod's menus (docs/menus.md).
"""
from __future__ import annotations

import json

from aptfile import OPS, REGISTER_CONSTANT, pools

BINARY = {0x0A: "+", 0x0B: "-", 0x0C: "*", 0x0D: "/", 0x0E: "==", 0x0F: "<", 0x10: "&&", 0x11: "||", 0x13: "eq", 0x21: "&", 0x29: "lt",
          0x3F: "%", 0x47: "+", 0x48: "<", 0x49: "==", 0x60: "&", 0x61: "|", 0x62: "^", 0x63: "<<", 0x64: ">>", 0x65: ">>>", 0x66: "===",
          0x67: ">", 0x68: "gt", 0x54: "instanceof"}
LEVEL = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "===": 6, "!=": 6, "!==": 6, "eq": 6, "<": 7, ">": 7, "<=": 7, ">=": 7, "lt": 7, "gt": 7,
         "instanceof": 7, "<<": 8, ">>": 8, ">>>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}
# pushed numbers with a sign, and their bits: every number from 128 to 250 of the disc's menus is stored as a short, so a byte of 255 is -1
SIGNED = {0xB5: 8, 0xB6: 16}
PUSHES = {0x59: "0", 0x5A: "1", 0x70: "this", 0x71: "_global", 0x73: "true", 0x74: "false", 0x75: "null", 0x76: "undefined"}
NEGATED = {"==": "!=", "!=": "==", "===": "!==", "!==": "===", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}
# what function2 puts in registers from 1 on, by the bit of its flags that asks for it
PRELOADS = [(0x01, "this"), (0x04, "arguments"), (0x10, "super"), (0x40, "_root"), (0x80, "_parent"), (0x100, "_global")]


class E:
    """An expression: its text, how tightly it binds, and for a string its value."""
    __slots__ = ("s", "level", "string", "binary")

    def __init__(self, s, level=99, string=None, binary=None):
        if len(s) > 1 << 16: s = "(too long to show)"  # a value that is doubled again and again
        self.s, self.level, self.string, self.binary = s, level, string, binary

    def at(self, level): return self.s if self.level >= level else f"({self.s})"


def quoted(s): return E(json.dumps(s, ensure_ascii=False), string=s)


def named(e): return e.string if e.string is not None and e.string.replace("_", "a").replace("$", "a").replace(".", "a").replace(":", "a").replace("/", "a").isalnum() else None


def binary(op, a, b): return E(f"{a.at(LEVEL[op])} {op} {b.at(LEVEL[op] + 1)}", LEVEL[op], binary=(op, a, b))


def negate(e):
    if e.binary and e.binary[0] in NEGATED: return binary(NEGATED[e.binary[0]], *e.binary[1:])
    if e.s.startswith("!") and e.level == 11: return E(e.s[1:])
    return E("!" + e.at(12), 11)


class _Script:
    def __init__(self, movie, code):
        self.m, self.code = movie, code
        self.names = [n for _, n in pools(movie, code)]
        self.place = {id(i): k for k, i in enumerate(code)}
        self.to = [self.place[id(i.to)] if i.to is not None else None for i in code]
        self.gotos = {}
        self.registers = [{}]

    def target(self, k):
        self.gotos.setdefault(k, f"L{len(self.gotos)}")
        return self.gotos[k]

    def constant(self, k):
        kind, v = self.m.constants[k]
        if kind == REGISTER_CONSTANT: return E(self.registers[-1].get(v, f"r{v}"))
        return quoted(v)

    def member(self, o, name):
        n = named(name)
        return E(f"{o.at(12)}.{n}" if n else f"{o.at(12)}[{name.s}]")

    def variable(self, name):
        n = named(name)
        return E(n if n else f"eval({name.s})")

    def block(self, lo, hi, stack, loop=None):
        """Statements of instructions lo..hi, as (where it starts, text or nested list). loop: (first, end) of the loop around it."""
        out, k = [], lo
        code, to = self.code, self.to

        def pop(): return stack.pop() if stack else E("?")
        def args(): 
            n = pop()
            return ", ".join(pop().s for _ in range(int(n.s) if n.s.isdigit() and int(n.s) < 64 else 0))
        def say(s): out.append((k, s))

        while k < hi:
            i, op = code[k], code[k].op
            back = [j for j in range(k, hi) if to[j] == k and OPS[code[j].op][1] == ">" and j >= k]
            if back and (loop is None or loop[0] != k):
                end = max(back) + 1
                body = self.block(k, end, stack, (k, end))
                if body and body[-1][1] == "continue;": body.pop()
                cond = "true"
                if body and isinstance(body[0][1], tuple) and body[0][1][0] == "if" and [s for _, s in body[0][1][2]] == ["break;"] and not body[0][1][3]:
                    cond = negate(body.pop(0)[1][1]).s
                out.append((k, ("while", cond, body)))
                k = end
                continue
            nxt = k + 1
            if op == 0: 
                if k != len(code) - 1: say("stop here;")
            elif op in PUSHES: stack.append(E(PUSHES[op]))
            elif op == 0x96: stack.extend(self.constant(v) for v in i.value)
            elif op == 0xA1: stack.append(quoted(i.value))
            elif op in (0xA2, 0xA3): stack.append(quoted(self.names[k]) if self.names[k] is not None else E(f"constant({i.value})"))
            elif op in SIGNED: stack.append(E(str(i.value - (i.value >> SIGNED[op] - 1 << SIGNED[op]))))
            elif op in (0xB4, 0xB7): stack.append(E(f"{i.value:g}" if op == 0xB4 else str(i.value)))
            elif op == 0xB9: stack.append(E(self.registers[-1].get(i.value, f"r{i.value}")))
            elif op == 0xAE: stack.append(self.variable(quoted(self.names[k] or "?")))
            elif op == 0xAF: stack.append(self.member(pop(), quoted(self.names[k] or "?")))
            elif op == 0xA4: stack.append(self.variable(quoted(i.value)))
            elif op == 0xA5: stack.append(self.member(pop(), quoted(i.value)))
            elif op == 0x1C: stack.append(self.variable(pop()))
            elif op == 0x4E: n = pop(); stack.append(self.member(pop(), n))
            elif op == 0x1D: v = pop(); say(f"{self.variable(pop()).s} = {v.s};")
            elif op == 0x4F: v, n = pop(), pop(); say(f"{self.member(pop(), n).s} = {v.s};")
            elif op == 0xA6: say(f"{self.variable(pop()).s} = {quoted(i.value).s};")
            elif op == 0xA7: n = pop(); say(f"{self.member(pop(), n).s} = {quoted(i.value).s};")
            elif op == 0x72: say(f"{self.variable(pop()).s} = 0;")
            elif op == 0x3C: v = pop(); say(f"var {self.variable(pop()).s} = {v.s};")
            elif op == 0x41: say(f"var {self.variable(pop()).s};")
            elif op in BINARY: b = pop(); a = pop(); stack.append(binary(BINARY[op], a, b))
            elif op == 0x12: stack.append(negate(pop()))
            elif op == 0x50: stack.append(binary("+", pop(), E("1")))
            elif op == 0x51: stack.append(binary("-", pop(), E("1")))
            elif op in (0x18, 0x4A, 0x4B, 0x44, 0x14, 0x32, 0x33, 0x30, 0x45):
                f = {0x18: "int", 0x4A: "Number", 0x4B: "String", 0x44: "typeof", 0x14: "length", 0x32: "ord", 0x33: "chr", 0x30: "random", 0x45: "targetPath"}[op]
                stack.append(E(f"{f}({pop().s})"))
            elif op == 0x4C: v = pop(); stack += [v, v]
            elif op == 0x4D: a, b = pop(), pop(); stack += [a, b]
            elif op == 0x17:
                if stack:
                    v = pop()
                    if v.s.endswith(")") and "(" in v.s: say(v.s + ";")
            elif op == 0x87:
                name = self.registers[-1].setdefault(i.value, f"r{i.value}")
                v = pop()
                if name != v.s: say(f"{name} = {v.s};")
                stack.append(E(name) if name.startswith("r") else v)
            elif op in (0x3D, 0x5B, 0x5C): f = pop(); v = E(f"{self.variable(f).s}({args()})"); stack.append(v) if op != 0x5B else say(v.s + ";")
            elif op in (0xB0, 0xB1): v = E(f"{self.names[k]}({args()})"); stack.append(v) if op == 0xB1 else say(v.s + ";")
            elif op in (0x52, 0x5D):
                n, o = pop(), pop(); f = o.at(12) if n.s in ('""', "undefined") else self.member(o, n).s
                v = E(f"{f}({args()})"); stack.append(v) if op == 0x52 else say(v.s + ";")
            elif op in (0xB2, 0xB3): o = pop(); v = E(f"{self.member(o, quoted(self.names[k] or '?')).s}({args()})"); stack.append(v) if op == 0xB3 else say(v.s + ";")
            elif op == 0x40: f = pop(); stack.append(E(f"new {self.variable(f).s}({args()})"))
            elif op == 0x53: n, o = pop(), pop(); stack.append(E(f"new {self.member(o, n).s}({args()})"))
            elif op == 0x42: stack.append(E(f"[{args()}]"))
            elif op == 0x43:
                n = pop(); pairs = [(pop(), pop()) for _ in range(int(n.s) if n.s.isdigit() else 0)]
                stack.append(E("{" + ", ".join(f"{b.string if b.string is not None else b.s}: {a.s}" for a, b in pairs) + "}"))
            elif op == 0x3E: say(f"return {pop().s};")
            elif op == 0x26: say(f"trace({pop().s});")
            elif op == 0x9A: t = pop(); say(f"command({pop().s}, {t.s});")
            elif op == 0x83: say(f"command({quoted(i.value[0]).s}, {quoted(i.value[1]).s});")
            elif op == 0x3A: n = pop(); stack.append(E(f"delete {self.member(pop(), n).s}"))
            elif op == 0x3B: stack.append(E(f"delete {self.variable(pop()).s}"))
            elif op == 0x22: n = pop(); stack.append(E(f"getProperty({pop().s}, {n.s})"))
            elif op == 0x23: v, n = pop(), pop(); say(f"setProperty({pop().s}, {n.s}, {v.s});")
            elif op == 0x24: d, t = pop(), pop(); say(f"duplicateMovieClip({pop().s}, {t.s}, {d.s});")
            elif op == 0x25: say(f"removeMovieClip({pop().s});")
            elif op == 0x69: b = pop(); say(f"{pop().s} extends {b.s};")
            elif op == 0x2B: o = pop(); stack.append(E(f"cast({pop().s}, {o.s})"))
            elif op == 0x2C: c = pop(); say(f"{c.s} implements {args()};")
            elif op in (0x46, 0x55): stack += [E("null"), E(f"each({pop().s})")]
            elif op == 0x8C: say(f"gotoAndStop({quoted(i.value).s});")
            elif op == 0x81: say(f"gotoAndStop({i.value + 1});")
            elif op == 0x9F: say(f"goto{'AndPlay' if i.value & 1 else 'AndStop'}({pop().s});")
            elif op in (0x04, 0x05, 0x06, 0x07, 0x09): say({4: "nextFrame", 5: "prevFrame", 6: "play", 7: "stop", 9: "stopAllSounds"}[op] + "();")
            elif op == 0x88: pass
            elif op in (0x8E, 0x9B):
                regs = {}
                if op == 0x8E:
                    regs = self.preloads(i)
                    for r, p in i.params:
                        if r: regs[r] = p
                self.registers.append(regs)
                body = self.block(nxt, to[k], [])
                self.registers.pop()
                f = ("function", f"{i.value or ''}({', '.join(p if op == 0x9B else p[1] for p in i.params)})", body)
                if i.value: out.append((k, f))
                else: stack.append(E(_inline(f)))
                nxt = to[k]
            elif op == 0x99:
                t = to[k]
                if loop and t == loop[0]: say("continue;")
                elif loop and t == loop[1]: say("break;")
                elif t != nxt: say(f"goto {self.target(t)};")
            elif op in (0x9D, 0xB8):
                cond, t = pop(), to[k]
                if op == 0xB8: cond = negate(cond)
                # `a && b`, `a || b`: the value stays on the stack, and is thrown away where the second one is worked out
                if k + 1 < hi and code[k + 1].op == 0x17 and k < t <= hi and stack and stack[-1].s in (cond.s, negate(cond).s):
                    a = stack.pop()
                    inner = [E("?")]
                    side = self.block(k + 1, t, inner, loop)
                    if not side and len(inner) == 1:
                        stack.append(binary("||" if cond.s == a.s else "&&", a, inner[0]))
                        k = t
                        continue
                    stack.append(a)
                if loop and t == loop[1]: out.append((k, ("if", cond, [(k, "break;")], [])))
                elif loop and t == loop[0]: out.append((k, ("if", cond, [(k, "continue;")], [])))
                elif k < t <= hi:
                    last = t - 1
                    other = to[last] if last > k and code[last].op == 0x99 and to[last] is not None and t <= to[last] <= hi and not (loop and to[last] in loop) else None
                    s1, s2 = list(stack), list(stack)
                    yes = self.block(k + 1, last if other else t, s1, loop)
                    no = self.block(t, other, s2, loop) if other else []
                    if other and not yes and not no and len(s1) == len(s2) == len(stack) + 1:
                        stack.append(E(f"{negate(cond).at(1)} ? {s1[-1].at(1)} : {s2[-1].at(1)}", 0))
                    else:
                        out.append((k, ("if", negate(cond), yes, no)))
                        stack[:] = s1 if len(s1) <= len(s2) or not other else s2
                    nxt = other or t
                else: out.append((k, ("if", cond, [(k, f"goto {self.target(t)};")], [])))
            elif op == 0x94:
                out.append((k, ("with", pop().s, self.block(nxt, to[k], [], loop)))); nxt = to[k]
            else: say(f"<{i.name}>;")
            k = nxt
        return out

    @staticmethod
    def preloads(i):
        """Registers a function2 finds filled. EA's word: how many registers in the low half, then the flags of SWF's DefineFunction2."""
        flags, out, r = i.flags >> 16, {}, 1
        for bit, what in PRELOADS:
            if flags & bit: out[r] = what; r += 1
        return out


def _render(block, gotos, depth=0):
    pad, out = "  " * depth, []
    for k, s in block:
        if k in gotos: out.append(f"{gotos[k]}:")
        if isinstance(s, str): out += [pad + l for l in s.split("\n")]
        elif s[0] == "if":
            out.append(f"{pad}if ({s[1].s}) {{"); out += _render(s[2], gotos, depth + 1)
            if s[3]: out.append(f"{pad}}} else {{"); out += _render(s[3], gotos, depth + 1)
            out.append(pad + "}")
        else:
            head = f"while ({s[1]})" if s[0] == "while" else f"with ({s[1]})" if s[0] == "with" else f"function {s[1]}"
            out += [f"{pad}{head} {{", *_render(s[2], gotos, depth + 1), pad + "}"]
    return out


def _inline(f):
    body = _render(f[2], {}, 1)
    return f"function {f[1]} {{\n" + "\n".join(body) + "\n}" if body else f"function {f[1]} {{}}"


def script(movie, code) -> list[str]:
    s = _Script(movie, code)
    try: blocks = s.block(0, len(code), [])
    except RecursionError: return ["(too deeply nested to show)"]
    lines = _render(blocks, s.gotos)
    shown = "\n".join(lines)
    lines += [f"{name}: (instruction {k})" for k, name in s.gotos.items() if f"{name}:" not in shown.split("\n")]
    return lines
