"""A small machine for the instructions tools/apt/actionscript.py makes, so tests can run menu script without the game."""
from aptfile import CODES, pools

UNDEFINED = None


def number(v):
    try: f = float(v or 0)
    except (TypeError, ValueError): return float("nan")
    return int(f) if f == int(f) else f


def text(v): return "undefined" if v is None else "true" if v is True else "false" if v is False else str(v)


class Clip(dict):
    """A clip or object: members in a dict; native: name -> function(args) for methods the game would have."""
    def __init__(self, *a, **native): super().__init__(*a); self.native = native


def run(movie, code, variables=None, on_command=None, limit=100000):
    root = variables if isinstance(variables, Clip) else Clip(variables or {})
    root.setdefault("commands", [])
    names = {id(i): n for i, n in pools(movie, code)}
    place = {id(i): k for k, i in enumerate(code)}
    left = [limit]

    def execute(k, end, scopes, this):
        stack = []
        pop = lambda: stack.pop() if stack else UNDEFINED
        def find(n):
            for s in reversed(scopes):
                if n in s: return s
            return None
        def member(o, n):
            if isinstance(o, list): return len(o) if n == "length" else o[int(number(n))] if 0 <= number(n) < len(o) else UNDEFINED
            if isinstance(o, str): return len(o) if n == "length" else UNDEFINED
            return o.get(text(n)) if isinstance(o, dict) else UNDEFINED
        def call(f, args, me): return f(args, me) if callable(f) else UNDEFINED
        while k < end:
            left[0] -= 1
            if left[0] < 0: raise RuntimeError("the script does not end")
            i, k = code[k], k + 1
            op = i.name
            if op == "end": return UNDEFINED
            elif op == "constants": pass
            elif op == "push_constant": stack.append(names[id(i)])
            elif op in ("push_string", "push_byte", "push_short", "push_long", "push_float"): stack.append(i.value)
            elif op in ("push_zero", "push_one"): stack.append(int(op == "push_one"))
            elif op in ("push_true", "push_false"): stack.append(op == "push_true")
            elif op in ("push_null", "push_undefined"): stack.append(UNDEFINED)
            elif op == "push_this": stack.append(this)
            elif op == "push_global": stack.append(root.setdefault("_global", Clip()))
            elif op == "pop": pop()
            elif op == "to_number": stack.append(number(pop()))
            elif op == "to_string": stack.append(text(pop()))
            elif op == "to_integer": stack.append(int(number(pop())))
            elif op == "duplicate": stack.append(stack[-1])
            elif op == "not": stack.append(not pop())
            elif op == "add":
                b, a = pop(), pop(); stack.append(text(a) + text(b) if isinstance(a, str) or isinstance(b, str) else number(a) + number(b))
            elif op in ("subtract", "multiply", "divide", "modulo"):
                b, a = number(pop()), number(pop())
                stack.append(a - b if op == "subtract" else a * b if op == "multiply" else (a / b if op == "divide" else a % b) if b else float("nan"))
            elif op in ("less", "greater"):
                b, a = pop(), pop()
                if not (isinstance(a, str) and isinstance(b, str)): a, b = number(a), number(b)
                stack.append(a < b if op == "less" else a > b)
            elif op in ("equals", "strict_equals"):
                b, a = pop(), pop()
                if op == "equals" and isinstance(a, str) != isinstance(b, str) and a is not None and b is not None: a, b = number(a), number(b)
                stack.append(a == b)
            elif op in ("increment", "decrement"): stack.append(number(pop()) + (1 if op == "increment" else -1))
            elif op == "get_variable":
                n = pop(); s = find(n); stack.append(s[n] if s is not None else {"this": this, "_root": root}.get(n))
            elif op == "set_variable": v, n = pop(), pop(); (find(n) if find(n) is not None else scopes[0])[n] = v
            elif op == "define_local": v, n = pop(), pop(); scopes[-1][n] = v
            elif op == "declare_local": scopes[-1].setdefault(pop(), UNDEFINED)
            elif op == "get_member": n = pop(); stack.append(member(pop(), n))
            elif op == "set_member":
                v, n, o = pop(), pop(), pop()
                if isinstance(o, list):
                    n = int(number(n)); o += [UNDEFINED] * (n + 1 - len(o)); o[n] = v
                elif isinstance(o, dict): o[text(n)] = v
            elif op == "delete": n, o = pop(), pop(); isinstance(o, dict) and o.pop(n, None); stack.append(True)
            elif op == "init_array": stack.append([pop() for _ in range(pop())])
            elif op == "init_object":
                o = Clip()
                for _ in range(pop()): v = pop(); o[pop()] = v
                stack.append(o)
            elif op == "type_of":
                v = pop(); stack.append("undefined" if v is None else "string" if isinstance(v, str) else "boolean" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "function" if callable(v) else "object")
            elif op in ("call_function", "new_object"):
                n = pop(); args = [pop() for _ in range(pop())]
                if op == "new_object": stack.append([] if n == "Array" else Clip()); continue
                s = find(n)
                stack.append(call(s[n] if s is not None else UNDEFINED, args, this))
            elif op == "call_method":
                n, o = pop(), pop(); args = [pop() for _ in range(pop())]
                if isinstance(o, str): stack.append({"split": lambda: o.split(args[0]), "substr": lambda: o[int(args[0]):][:int(args[1]) if len(args) > 1 else None], "charAt": lambda: o[int(args[0]):][:1], "indexOf": lambda: o.find(args[0])}[n]())
                elif isinstance(o, list) and n == "push": o.append(args[0]); stack.append(len(o))
                elif isinstance(o, Clip) and n in o.native: stack.append(o.native[n](*args))
                else: stack.append(call(member(o, n), args, o))
            elif op == "command":
                target, asked = pop(), pop()
                root["commands"].append(asked)
                if on_command:
                    for part in filter(None, (on_command(asked) or "").split("&")):
                        a, _, b = part.partition("="); (target if isinstance(target, dict) else root)[a] = b
            elif op == "branch": k = place[id(i.to)]
            elif op == "branch_if_true":
                if pop(): k = place[id(i.to)]
            elif op == "function":
                first, last, params, closure = k, place[id(i.to)], i.params, list(scopes)
                def f(args, me, first=first, last=last, params=params, closure=closure):
                    return execute(first, last, closure + [dict(zip(params, list(args) + [UNDEFINED] * len(params)))], me)
                if i.value: scopes[-1][i.value] = f
                else: stack.append(f)
                k = last
            elif op == "return": return pop()
            else: raise NotImplementedError(op)
        return UNDEFINED
    execute(0, len(code), [root], root)
    root["call"] = lambda name, *args: root[name](list(args), root)
    return root


assert "command" in CODES
