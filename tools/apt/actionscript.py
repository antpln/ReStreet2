#!/usr/bin/env python3
"""Turns a small script language, a part of ActionScript 1, into the instructions of a menu movie.

  code = compile_script(movie, "function OnPressButton(which, button) { ... }")

The SDK writes its menus' behaviour in it (tools/apt/menu_parts.as) and turns mods' declared conditions and actions into it. A mod never
brings script of its own. The game's virtual machine is old Flash: everything is a variable of the clip the code runs in, `var` in a
function is local, + joins texts as soon as one side is a text.

Statements: var, assignment (= += -= ++ --), if/else, while, for(;;), break, continue, return, function, expressions; command(text, target).
Expressions: numbers, "texts", true false null undefined, names, a.b, a[b], f(x), new F(x), [a, b], {a: b}, function (x) {},
! - * / % + < > <= >= == != === && || ?:, typeof x.
"""
from __future__ import annotations

import re

from aptfile import CODES, Ins

TOKEN = re.compile(r"""\s+|//[^\n]*|/\*.*?\*/|(?P<number>\d+\.\d+|\d+)|(?P<text>"(?:[^"\\\n]|\\.)*")|(?P<name>[A-Za-z_$][\w$]*)
|(?P<sign>===|!==|&&|\|\||[=!<>+\-*/%]=|\+\+|--|[-+*/%=<>!?:;,.(){}\[\]])""", re.X | re.S)
BINARY = [{"||"}, {"&&"}, {"==", "!=", "===", "!=="}, {"<", ">", "<=", ">="}, {"+", "-"}, {"*", "/", "%"}]
OPERATION = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide", "%": "modulo", "<": "less", ">": "greater", "==": "equals", "===": "strict_equals"}
WORDS = {"true": "push_true", "false": "push_false", "null": "push_null", "undefined": "push_undefined", "this": "push_this", "_global": "push_global"}
CONVERT = {"Number": "to_number", "String": "to_string", "int": "to_integer"}
RESERVED = {"var", "if", "else", "while", "for", "break", "continue", "return", "function", "new", "typeof", "delete", "in", *WORDS}


class ScriptError(ValueError):
    pass


def I(name, value=None, to=None, **more): return Ins(CODES[name], value, to, **more)


def push_number(v):
    if isinstance(v, bool): return I("push_true" if v else "push_false")
    if isinstance(v, float) and v != int(v): return I("push_float", v)
    v = int(v)
    if v in (0, 1): return I("push_one" if v else "push_zero")
    return I("push_byte", v) if 0 <= v < 128 else I("push_short", v) if 0 <= v < 32768 else I("push_long", v)


class _Compiler:
    def __init__(self, movie, source):
        self.movie, self.source, self.tokens, self.at = movie, source, [], 0
        k = 0
        while k < len(source):
            m = TOKEN.match(source, k)
            if not m: raise ScriptError(f"line {source.count(chr(10), 0, k) + 1}: {source[k]!r} is not part of the language")
            if m.lastgroup: self.tokens.append((m.lastgroup, m[0], k))
            k = m.end()
        self.tokens.append(("end", "", len(source)))
        self.out, self.loops, self.depth = [], [], 0

    def fail(self, what): raise ScriptError(f"line {self.source.count(chr(10), 0, self.tokens[self.at][2]) + 1}: {what}, found {self.tokens[self.at][1]!r}")
    def peek(self): return self.tokens[self.at][1] if self.tokens[self.at][0] != "text" else None
    def take(self): self.at += 1; return self.tokens[self.at - 1]

    def accept(self, sign):
        if self.peek() == sign and self.tokens[self.at][0] != "end": self.at += 1; return True
        return False

    def expect(self, sign):
        if not self.accept(sign): self.fail(f"expected {sign!r}")

    def name(self):
        if self.tokens[self.at][0] != "name" or self.peek() in RESERVED: self.fail("expected a name")
        return self.take()[1]

    def emit(self, name, value=None, to=None, **more):
        self.out.append(I(name, value, to, **more))
        return self.out[-1]

    def mark(self):
        """A place to go to: an instruction that does nothing, dropped at the end."""
        self.out.append(Ins(-1))
        return self.out[-1]

    # -- statements
    def block(self):
        if self.accept("{"):
            while not self.accept("}"): self.statement()
        else: self.statement()

    def statement(self):
        self.depth += 1
        if self.depth > 60: self.fail("too many statements inside each other")
        word = self.peek()
        if self.accept(";"): pass
        elif word == "{": self.block()
        elif word == "function" and self.tokens[self.at + 1][0] == "name": self.at += 1; self.function(self.name())
        elif word == "var": self.simple(); self.expect(";")
        elif self.accept("if"):
            self.expect("("); self.expression(); self.expect(")")
            self.emit("not"); skip = self.emit("branch_if_true")
            self.block()
            if self.accept("else"):
                over = self.emit("branch"); skip.to = self.mark(); self.block(); over.to = self.mark()
            else: skip.to = self.mark()
        elif self.accept("while"):
            again = self.mark(); self.expect("("); self.expression(); self.expect(")")
            self.emit("not"); leave = self.emit("branch_if_true")
            self.loops.append(([leave], [], again)); self.block()
            self.emit("branch", None, again); self.end_loop(again)
        elif self.accept("for"):
            self.expect("(")
            if not self.accept(";"): self.simple(); self.expect(";")
            again, leave = self.mark(), []
            if self.peek() != ";": self.expression(); self.emit("not"); leave = [self.emit("branch_if_true")]
            self.expect(";")
            step, depth = self.at, 0
            while depth or self.peek() != ")":
                if self.tokens[self.at][0] == "end": self.fail("expected ')'")
                depth += (self.peek() == "(") - (self.peek() == ")"); self.at += 1
            self.at += 1
            self.loops.append((leave, [], None)); self.block()
            after, self.at = self.at, step
            place = self.mark()
            if self.peek() != ")": self.simple()
            self.at = after
            self.emit("branch", None, again); self.end_loop(place)
        elif self.accept("break"):
            if not self.loops: self.fail("break outside a loop")
            self.loops[-1][0].append(self.emit("branch")); self.expect(";")
        elif self.accept("continue"):
            if not self.loops: self.fail("continue outside a loop")
            self.loops[-1][1].append(self.emit("branch")); self.expect(";")
        elif self.accept("return"):
            if self.peek() == ";": self.emit("push_undefined")
            else: self.expression()
            self.emit("return"); self.expect(";")
        else: self.simple(); self.expect(";")
        self.depth -= 1

    def end_loop(self, again):
        leave, more, _ = self.loops.pop()
        end = self.mark()
        for i in leave: i.to = end
        for i in more: i.to = again

    def simple(self):
        """A var, an assignment, ++, --, or an expression whose value is not used."""
        if self.accept("var"):
            while True:
                self.emit("push_string", self.name())
                if self.accept("="): self.expression(); self.emit("define_local")
                else: self.emit("declare_local")
                if not self.accept(","): return
        if self.peek() == "command" and self.tokens[self.at + 1][1] == "(":
            self.at += 2; self.expression(); self.expect(","); self.expression(); self.expect(")"); self.emit("command"); return
        if self.peek() in ("stop", "play") and self.tokens[self.at + 1][1] == "(" and self.tokens[self.at + 2][1] == ")": name = self.take()[1]; self.at += 2; self.emit(name); return
        if self.accept("delete"): self.reference(self.postfix()); self.emit("delete"); self.emit("pop"); return
        start = len(self.out)
        kind = self.postfix()
        op = self.peek()
        if op in ("=", "+=", "-=", "*=", "/=", "++", "--") and self.tokens[self.at][0] == "sign":
            if kind == "value": self.fail("this cannot be assigned to")
            self.at += 1
            target = self.target(start, kind)
            if op == "=": self.expression()
            else:
                self.out += [Ins(i.op, i.value, None) for i in self.out[start:]] if not any(i.to or i.op == -1 for i in self.out[start:]) else self.fail("too much for this kind of assignment")
                self.emit("get_variable" if target == "variable" else "get_member")
                if op in ("++", "--"): self.emit("increment" if op == "++" else "decrement")
                else: self.expression(); self.emit(OPERATION[op[0]])
            self.emit("set_variable" if target == "variable" else "set_member")
        else: self.emit("pop")

    def target(self, start, kind):
        self.out.pop()  # the get_variable or get_member that would read it
        return kind

    # -- expressions
    def expression(self): self.ternary()

    def ternary(self):
        self.binary(0)
        if self.accept("?"):
            self.emit("not"); other = self.emit("branch_if_true"); self.expression(); self.expect(":")
            over = self.emit("branch"); other.to = self.mark(); self.expression(); over.to = self.mark()

    def binary(self, level):
        if level == len(BINARY): return self.unary()
        self.binary(level + 1)
        while self.tokens[self.at][0] == "sign" and self.peek() in BINARY[level]:
            op = self.take()[1]
            if op in ("&&", "||"):
                self.emit("duplicate")
                if op == "&&": self.emit("not")
                out = self.emit("branch_if_true"); self.emit("pop"); self.binary(level + 1); out.to = self.mark()
                continue
            self.binary(level + 1)
            opposite = {"!=": "==", "!==": "===", "<=": ">", ">=": "<"}.get(op)
            self.emit(OPERATION[opposite or op])
            if opposite: self.emit("not")

    def unary(self):
        self.depth += 1
        if self.depth > 60: self.fail("too many brackets inside each other")
        if self.accept("!"): self.unary(); self.emit("not")
        elif self.accept("-"):
            if self.tokens[self.at][0] == "number" and self.tokens[self.at + 1][1] not in (".", "["): v = -float(self.take()[1]); self.out.append(I("push_float", v) if v != int(v) else I("push_long", int(v)))
            else: self.emit("push_zero"); self.unary(); self.emit("subtract")
        elif self.accept("typeof"): self.unary(); self.emit("type_of")
        else: self.postfix()
        self.depth -= 1

    def arguments(self):
        """f(a, b): the last argument is pushed first, then how many."""
        parts = []
        while not self.accept(")"):
            if parts: self.expect(",")
            before, self.out = self.out, []
            self.expression()
            parts.append(self.out); self.out = before
        for p in reversed(parts): self.out += p
        self.out.append(push_number(len(parts)))

    def postfix(self):
        """Returns what was read last: "variable", "member" or "value"."""
        start = len(self.out)
        kind, text, _ = self.tokens[self.at]
        if kind == "number": self.at += 1; self.out.append(push_number(float(text) if "." in text else int(text))); what = "value"
        elif kind == "text": self.at += 1; self.emit("push_string", unquote(text)); what = "value"
        elif text in WORDS: self.at += 1; self.emit(WORDS[text]); what = "value"
        elif self.accept("("): self.expression(); self.expect(")"); what = "value"
        elif self.accept("["):
            self.brackets("]", "init_array"); what = "value"
        elif self.accept("{"):
            count = 0
            while not self.accept("}"):
                if count: self.expect(",")
                self.emit("push_string", self.take()[1].strip('"')); self.expect(":"); self.expression(); count += 1
            self.out.append(push_number(count)); self.emit("init_object"); what = "value"
        elif self.accept("function"): self.function(""); what = "value"
        elif self.accept("new"):
            name = self.name(); self.expect("("); self.arguments(); self.emit("push_string", name); self.emit("new_object"); what = "value"
        elif text in CONVERT and self.tokens[self.at + 1][1] == "(":  # instructions here, not functions: calling them by name does nothing
            self.at += 2; self.expression(); self.expect(")"); self.emit(CONVERT[text]); what = "value"
        else: self.emit("push_string", self.name()); self.emit("get_variable"); what = "variable"
        while True:
            if self.accept("."): self.emit("push_string", self.name()); self.emit("get_member"); what = "member"
            elif self.accept("["): self.expression(); self.expect("]"); self.emit("get_member"); what = "member"
            elif self.accept("("):
                target = self.out[start:]
                del self.out[start:]
                self.arguments()
                if what in ("variable", "member"): target.pop()
                else: self.fail("only a name can be called")
                self.out += target
                self.emit("call_function" if what == "variable" else "call_method"); what = "value"
            else: return what

    def brackets(self, close, op):
        parts = []
        while not self.accept(close):
            if parts: self.expect(",")
            before, self.out = self.out, []
            self.expression(); parts.append(self.out); self.out = before
        for p in reversed(parts): self.out += p
        self.out.append(push_number(len(parts))); self.emit(op)

    def reference(self, kind):
        if kind != "member": self.fail("delete needs a.b")
        self.out.pop()

    def function(self, name):
        self.expect("(")
        params = []
        while not self.accept(")"):
            if params: self.expect(",")
            params.append(self.name())
        head = self.emit("function", name, params=params)
        loops, self.loops = self.loops, []
        if self.peek() != "{": self.fail("expected '{'")
        self.block()
        self.loops = loops
        head.to = self.mark()


def unquote(text): return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), text[1:-1])


def compile_script(movie, source: str) -> list[Ins]:
    c = _Compiler(movie, source)
    while c.tokens[c.at][0] != "end": c.statement()
    code = c.out + [I("end")]
    # places to go to become the instruction after them
    real, following = {}, None
    for i in reversed(code):
        if i.op == -1: real[id(i)] = following
        else: following = i
    for i in code:
        if i.to is not None: i.to = real.get(id(i.to), i.to)
    code = [i for i in code if i.op != -1]
    return pooled(movie, code)


def pooled(movie, code):
    """Texts that are used more than once, or name something, come from a pool as the game's own actions have it: shorter and faster."""
    count = {}
    for i in code:
        if i.name == "push_string": count[i.value] = count.get(i.value, 0) + 1
    pool = sorted((s for s, n in count.items() if n > 1), key=lambda s: -count[s])[:255]
    if not pool: return code
    place = {s: k for k, s in enumerate(pool)}
    for i in code:
        if i.name == "push_string" and i.value in place: i.op, i.value = CODES["push_constant"], place[i.value]
    return [I("constants", [movie.constant(s) for s in pool])] + code
