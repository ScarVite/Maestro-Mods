"""Reads Maestro's save game (%LOCALAPPDATA%\\Maestro\\Saved\\SaveGames\\MaestroSave.sav, Unreal GVAS format) into
plain Python values: unlocked items, per song/difficulty stats (score, max score, accuracy, stars), play counts.
Read-only; the save is never written.
"""
import os, struct
from pathlib import Path

from .uasset import Reader

SAVE = Path(os.path.expandvars(r'%LOCALAPPDATA%\Maestro\Saved\SaveGames\MaestroSave.sav'))
NATIVE = {'Vector': '<3f', 'Vector2D': '<2f', 'Rotator': '<3f', 'Quat': '<4f', 'LinearColor': '<4f', 'Guid': '<4I',
          'DateTime': '<q', 'Timespan': '<q', 'IntPoint': '<2i'}


def read(path=SAVE):
    """(save class, {property: value})"""
    r = Reader(Path(path).read_bytes())
    assert r.take(4) == b'GVAS', 'not an Unreal save game'
    r.i32(); r.i32()                                  # save game version, package version
    r.take(6); r.u32(); r.fstr()                      # engine version
    r.i32(); r.take(20 * r.i32())                     # custom versions
    cls = r.fstr()
    return cls, props(r)


def props(r):
    out = {}
    while True:
        name = r.fstr()
        if name == 'None' or r.p >= len(r.b): return out
        typ = r.fstr()
        size = r.i32(); r.i32()
        extra = None
        if typ == 'StructProperty': extra = r.fstr(); r.take(16)
        elif typ == 'BoolProperty': extra = r.take(1)[0]
        elif typ in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty'): extra = r.fstr()
        elif typ == 'MapProperty': extra = (r.fstr(), r.fstr())
        if r.take(1)[0]: r.take(16)                   # property GUID
        end = r.p + size
        try:
            out[name] = value(r, typ, extra, end)
        except Exception:                              # unknown layout: keep the raw bytes, stay in sync
            out[name] = r.b[end - size:end].hex()
        r.p = end


def value(r, typ, extra, end):
    if typ == 'BoolProperty': return bool(extra)
    if typ == 'StructProperty': return struct_value(r, extra)
    if typ == 'ArrayProperty':
        n = r.i32()
        if extra == 'StructProperty':                  # one inner tag, then the elements
            r.fstr(); r.fstr(); r.i32(); r.i32(); sname = r.fstr(); r.take(17)
            return [struct_value(r, sname) for _ in range(n)]
        return [element(r, extra) for _ in range(n)]
    if typ == 'SetProperty':
        r.i32()
        return [element(r, extra) for _ in range(r.i32())]
    if typ == 'MapProperty':
        r.i32()
        return {str(element(r, extra[0])): element(r, extra[1]) for _ in range(r.i32())}
    if typ in ('ByteProperty',) and extra == 'None': return r.take(1)[0]
    return element(r, typ)


def struct_value(r, name):
    if name in NATIVE:
        fmt = NATIVE[name]
        v = struct.unpack_from(fmt, r.b, r.p); r.p += struct.calcsize(fmt)
        return list(v)
    return props(r)


def element(r, typ):
    if typ == 'IntProperty': return r.i32()
    if typ == 'FloatProperty': return round(r.f32(), 4)
    if typ in ('NameProperty', 'StrProperty', 'EnumProperty', 'ObjectProperty', 'ByteProperty'): return r.fstr()
    if typ == 'SoftObjectProperty': p = r.fstr(); r.fstr(); return p
    if typ == 'BoolProperty': return bool(r.take(1)[0])
    if typ == 'StructProperty': return props(r)       # map values / set elements of struct type are tagged
    raise ValueError(typ)
