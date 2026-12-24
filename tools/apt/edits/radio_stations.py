"""The Radio Stations screen (f_OPTIONS_i_1000) lists the stations mods add after the game's four.

The stations come from the JSON file RESTREET_RADIO_STATIONS names: [{"name": ..., "description": ...}, ...], station 5 first
(tools/restreet_play.py writes it). The screen keeps two lists, the names and the descriptions, filled in its function
InitTheRealDatum, and moves through them by their length; NUM_RADIO_STATIONS sizes them. Each added station is two more entries,
put in after the game's fourth, and NUM_RADIO_STATIONS counts them. Picking one sends its index (4 for the first added) to the
game's own "setradioid", which the engine takes (radio_select in game/hooks.inc).

The function's code is in the middle of the screen's class stream, so the stream is copied with the entries put in: branches that
cross the place and the sizes of functions around it grow by what was put in, a multiple of 4 so the operands after it stay
aligned.
"""
import json
import os
import struct

from movie import ACTION, CONSTANTS, FUNCTION, FUNCTION2, INIT_ACTION, PUSH_STRING

MAX_STATIONS = 60  # station ids 4..63: hooks.inc and the engine take ids up to 127
GET_MEMBER, SET_MEMBER, PUSH_ZERO, PUSH_ONE, PUSH_BYTE, POP, DEFINE_LOCAL = 0x4E, 0x4F, 0x59, 0x5A, 0xB5, 0x17, 0x3C
GET_CONSTANT_VARIABLE, PUSH_CONSTANT = 0xAE, 0xA2
BRANCHES = (0x99, 0x9D, 0xB8)  # a word: where to go, from the end of the instruction
# Instructions that do nothing, by length: they fill what is put in to a multiple of 4
FILL = {0: b"", 1: bytes([PUSH_BYTE, 0, POP, PUSH_ONE, POP]), 2: bytes([PUSH_ONE, POP]), 3: bytes([PUSH_BYTE, 0, POP])}


def stations() -> list[dict]:
    path = os.environ.get("RESTREET_RADIO_STATIONS")
    out = json.loads(open(path, encoding="utf-8").read()) if path else []
    if len(out) > MAX_STATIONS:
        raise ValueError(f"{len(out)} radio stations; the screen takes {MAX_STATIONS}")
    return out


def class_stream(m):
    """(the slot that points to it, its instructions) of the action that defines InitTheRealDatum."""
    for item in m.all_items():
        if item.kind not in (ACTION, INIT_ACTION): continue
        slot = m.action_code(item)
        ops = m.code(m.u(slot))
        if any(o.op == FUNCTION2 and m.string(m.u(o.arg)) == "InitTheRealDatum" for o in ops):
            return slot, ops
    raise AssertionError("InitTheRealDatum was not found")


def constants(m, ops) -> list:
    """The constant each instruction pushes or names (None for others): its byte indexes the pool the stream's 0x88 set."""
    pool, out = [], []
    for o in ops:
        if o.op == CONSTANTS:
            pool = [m.u(m.u(o.arg + 4) + 4 * k) for k in range(m.u(o.arg))]
        out.append(m.constants[pool[m.b[o.arg]]] if o.op in (PUSH_CONSTANT, GET_CONSTANT_VARIABLE) and m.b[o.arg] < len(pool) else None)
    return out


def entries(m, at: int, array_byte: int, added: list[dict]) -> bytes:
    """mOptionsArray[0][4 + i] = name; mOptionsArray[1][4 + i] = description, as code that starts at `at` (its alignment counts)."""
    out = bytearray()
    for i, s in enumerate(added):
        for row, text in ((PUSH_ZERO, s["name"]), (PUSH_ONE, s.get("description", ""))):
            out += bytes([GET_CONSTANT_VARIABLE, array_byte, row, GET_MEMBER, PUSH_BYTE, 4 + i, PUSH_STRING])
            out += bytes(-(at + len(out)) % 4) + struct.pack("<I", m.append_string(text.encode("utf-8").decode("latin-1")))  # the game reads UTF-8; append_string writes a byte for a character
            out.append(SET_MEMBER)
    return bytes(out) + FILL[-len(out) % 4]


def edit(m, screen):
    added = stations()
    if not added: return
    slot, ops = class_stream(m)
    start = ops[0].at
    # after `mOptionsArray[1][RADIO_STATION_4] = "&~kRADIO_STATION_DESC_4"`
    names = constants(m, ops)
    place = [k for k in range(len(ops) - 5) if names[k] == "mOptionsArray" and ops[k + 1].op == PUSH_ONE and names[k + 3] == "RADIO_STATION_4"
             and names[k + 4] == "&~kRADIO_STATION_DESC_4" and ops[k + 5].op == SET_MEMBER]
    count = [k for k in range(len(ops) - 2) if names[k] == "NUM_RADIO_STATIONS" and ops[k + 1].op == PUSH_BYTE and ops[k + 2].op == DEFINE_LOCAL]
    assert len(place) == 1 and len(count) == 1, (place, count)
    cut = ops[place[0] + 5].end
    code = entries(m, cut, m.b[ops[place[0]].arg], added)
    grow = len(code)
    assert grow % 4 == 0
    m.b[ops[count[0] + 1].arg] = 4 + len(added)

    body = bytearray(m.b[start:ops[-1].end])
    for o in ops:
        rel = o.arg - start
        if o.op in BRANCHES:
            off = struct.unpack_from("<i", body, rel)[0]
            to = o.end + off
            if o.end <= cut < to: off += grow
            elif to < cut < o.end: off -= grow  # a branch back over the place (one that lands on the place runs the entries too)
            struct.pack_into("<i", body, rel, off)
        elif o.op in (FUNCTION2, FUNCTION):
            word = rel + (16 if o.op == FUNCTION2 else 12)
            size = struct.unpack_from("<I", body, word)[0]
            if o.end <= cut < o.end + size: struct.pack_into("<I", body, word, size + grow)
    body[cut - start:cut - start] = code
    at = m.append(bytes(start % 4) + bytes(body)) + start % 4
    m.put(slot, at)


def edit_pause(m, added: list[dict]) -> None:
    """The pause menu's Audio Options (f_INGAME_i_AudioOptions, in IG.VIV): its radio choice lists the added stations too. The choice is
    a component whose own action sets cp_numOptions to 4 and fills cp_arrOptions; the action gets the added names at its end."""
    if not added: return
    for item in m.all_items():
        slots = [m.action_code(item)] if item.kind in (ACTION, INIT_ACTION) else m.clip_code(item)
        for slot in slots:
            ops = m.code(m.u(slot))
            names = constants(m, ops)
            if "~kMENU_RADIOSTATIONS" not in names: continue
            count = [k for k in range(len(ops) - 2) if names[k] == "cp_numOptions" and ops[k + 1].op == PUSH_BYTE and m.b[ops[k + 1].arg] == 4]
            array = [ops[k] for k in range(len(ops)) if names[k] == "cp_arrOptions" and ops[k].op == GET_CONSTANT_VARIABLE]
            assert len(count) == 1 and array, (count, len(array))
            m.b[ops[count[0] + 1].arg] = 4 + len(added)
            code = []
            for i, s in enumerate(added):
                code += [(GET_CONSTANT_VARIABLE, m.b[array[0].arg]), (PUSH_BYTE, 4 + i), (PUSH_STRING, s["name"]), (SET_MEMBER, None)]
            m.put(slot, m._with_tail(m.u(slot), code))
            return
    raise AssertionError("the radio choice of the pause menu was not found")
