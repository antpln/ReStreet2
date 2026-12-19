"""PAL gameplay camera profiles inside cameras.viv. See docs/how-it-works.md."""

import math
import struct

import disc_layer
import refpack


def key(name):
    """The game's camera property id (0x246658 and 0x42c668)."""
    result = 5381
    for byte in name.encode("ascii"):
        result = (33 * result + (byte & ~32)) & 0xFFFFFFFF
    return result


PROFILES = {
    "side": ("SideCameraGame", "LargeSideCameraGame"),
    "end": ("EndCameraGame", "LargeEndCameraGame", "CloseEndCameraGame"),
}


def game_fov(degrees):
    """Vertical degrees to the PAL camera's horizontal radians at the native 4:3 aspect."""
    return 2 * math.atan(4 / 3 * math.tan(math.radians(degrees) / 2))


class Profile:
    """One named PAL match profile, with offsets into the original track for in-place edits."""

    def __init__(self, track, view, name):
        self.track = track
        self.name = name
        header = struct.pack("<II", 768, key(name))
        start = track.find(header)
        label = start + 104
        if start < 0 or track.count(header) != 1 or not track.startswith(view.title().encode() + b"Camera\0", label):
            raise ValueError(f"{name}: unrecognized camera layout")
        self.zoom = label + 116
        self.events = {}
        cursor = label + 164
        for _ in range(self.word(label + 156)):
            # An event id and a count, then (property, index, component, value).
            event, count = struct.unpack_from("<II", track, cursor)
            cursor += 8
            if count > (len(track) - cursor) // 16 or event in self.events:
                raise ValueError(f"{name}: invalid camera event {event}")
            self.events[event] = range(cursor, cursor + count * 16, 16)
            cursor += count * 16
        self.subjects = self.word(cursor + 12)
        if self.word(cursor + 8) != 513 or self.subjects not in (1, 2):
            raise ValueError(f"{name}: unrecognized tracking settings")
        self.initial = cursor + 68 + 20 * self.subjects
        if self.initial + 44 > len(track):
            raise ValueError(f"{name}: truncated camera settings")

    def word(self, at):
        return struct.unpack_from("<I", self.track, at)[0]

    def value(self, at):
        return struct.unpack_from("<f", self.track, at)[0]

    def describe(self):
        import stadium_model
        angle = self.value(self.zoom)
        return {
            "profile": self.name,
            "distance_m": round(abs(self.value(self.initial)) / stadium_model.INCHES, 3),
            "pitch": round(math.degrees(self.value(self.initial + 4)), 2),
            "heading": round(math.degrees(self.value(self.initial + 16)), 2),
            "fov": round(math.degrees(2 * math.atan(0.75 * math.tan(angle / 2))), 2),
            "events": list(self.events),
        }

    def apply(self, result, options):
        if "fov" in options:
            angle = game_fov(options["fov"])
            struct.pack_into("<ff", result, self.zoom, angle, angle)

        distance = key("BaseDistance")
        pitch = (key("PitchCurrent"), key("PitchDesired"))

        def patch(at, prop):
            if prop == distance and "distance_scale" in options:
                struct.pack_into("<f", result, at, self.value(at) * options["distance_scale"])
            elif prop in pitch and "pitch" in options:
                struct.pack_into("<f", result, at, math.radians(options["pitch"]))

        for changes in self.events.values():
            for at in changes:
                prop, index, component = struct.unpack_from("<III", self.track, at)
                if index == component == 0:
                    patch(at + 12, prop)
        for i, prop in enumerate((distance, *pitch)):
            patch(self.initial + 4 * i, prop)


ARCHIVE = "DATA/INITSTAZ.BIG"


def unpack(data, name):
    for member, at, size in disc_layer.big_index(data):
        if member == name:
            return refpack.decode(data[at:at + size])
    raise ValueError(f"missing camera archive {name}")


def profiles(data, views):
    for name, at, size in disc_layer.big_index(data):
        if name.endswith("Ct.bin"):
            track = data[at:at + size]
            for view in views:
                for profile in PROFILES[view]:
                    try:
                        yield name, at, view, Profile(track, view, profile)
                    except (ValueError, struct.error) as error:
                        raise ValueError(f"{name}: {error}") from error


def describe(big):
    data = unpack(unpack(big, "initstay.big"), "cameras.viv")
    for name, _, view, profile in profiles(data, PROFILES):
        yield {"track": name, "view": view, **profile.describe()}


def camera_archive(big, settings):
    """Keep member offsets inside cameras.viv intact, then recompress its two containers."""
    def replace(data, name, payload):
        return disc_layer.big_replace(data, None, {name: (refpack.encode(payload), len(payload))}, align=16)[0]

    inner = unpack(big, "initstay.big")
    data = unpack(inner, "cameras.viv")
    result = bytearray(data)
    found = False
    for _, at, view, profile in profiles(data, settings):
        found = True
        profile.apply(memoryview(result)[at:at + len(profile.track)], settings[view])
    if not found:
        raise ValueError("no venue camera tracks")
    return replace(big, "initstay.big", replace(inner, "cameras.viv", bytes(result)))
