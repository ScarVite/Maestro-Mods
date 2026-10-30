"""Uncompressed UI textures (covers, portraits) cloned from a cooked PF_B8G8R8A8 Texture2D of the game.

Cooked Texture2D tail (after the property list): i32 0 (no object GUID) | 2 x u16 strip flags | i32 bCooked |
FName pixel format | i64 skip (absolute offset of the closing None FName) | i32 SizeX, SizeY | u32 packed (slices) |
FString "PF_..." | i32 first mip | i32 mip count | per mip: i32 bCooked, u32 bulk flags 0x48 (inline), i32 count,
i32 size, i64 absolute payload offset, payload, i32 SizeX, SizeY, SizeZ | i32 bIsVirtual | FName None.
"""
import hashlib, struct

from .uasset import Package, Reader, export_props, fstr, get, set_export_props

TEMPLATE = 'Maestro/Content/UI/Book/Textures/TRACK_LORE/COMPOSER/T_Unknown_Wellerman'  # 256x307 PF_B8G8R8A8, 1 mip


def make_texture(ua, ue, new_pkg, pixels, w, h):
    """New Texture2D package `new_pkg` (e.g. /Game/Mods/X/T_X_Cover) from template bytes and BGRA pixels (w*h*4)."""
    assert len(pixels) == w * h * 4
    pkg = Package(ua, ue)
    old_pkg = pkg.names[0] if pkg.names[0].startswith('/Game/') else next(n for n in pkg.names if n.startswith('/Game/'))
    old_obj, new_obj = old_pkg.rsplit('/', 1)[1], new_pkg.rsplit('/', 1)[1]
    if new_pkg != old_pkg:
        pkg.names = [new_pkg if n == old_pkg else new_obj if n == old_obj else n for n in pkg.names]
        pkg.s['guid'] = hashlib.md5(new_pkg.encode()).digest()
    props, tail = export_props(pkg, 0)
    get(props, 'ImportedSize').value = struct.pack('<ii', w, h)
    if new_pkg != old_pkg:
        get(props, 'LightingGuid').value = hashlib.md5((new_pkg + '#lighting').encode()).digest()

    r = Reader(tail)
    assert r.i32() == 0
    r.take(4)  # strip flags
    assert r.i32() == 1, 'expected a cooked texture'
    r.take(8)  # pixel format FName
    head = tail[:r.p]
    r.i64(); r.i32(); r.i32()
    packed = r.u32()
    fmt, first, mips = r.fstr(), r.i32(), r.i32()
    assert fmt == 'PF_B8G8R8A8' and first == 0 and mips == 1, f'unexpected texture template ({fmt}, {mips} mips)'
    none = tail[-8:]  # closing None FName

    mip_head = struct.pack('<iiI', w, h, packed) + fstr(fmt) + struct.pack('<ii', 0, 1) + struct.pack('<iIii', 1, 0x48, len(pixels), len(pixels))
    body_tail = struct.pack('<iiii', w, h, 1, 0)  # mip SizeX/Y/Z, bIsVirtual
    new_tail = head + struct.pack('<q', 0) + mip_head + struct.pack('<q', 0) + pixels + body_tail + none
    set_export_props(pkg, 0, props, new_tail)

    pkg.save()  # lay out once to learn absolute offsets, then patch them (sizes don't change)
    e = pkg.exports[0]
    start = len(e['data']) - len(new_tail)
    skip_at = start + len(head)
    payload_offset_at = skip_at + 8 + len(mip_head)
    payload = payload_offset_at + 8
    data = bytearray(e['data'])
    struct.pack_into('<q', data, skip_at, e['off'] + payload + len(pixels) + len(body_tail))
    struct.pack_into('<q', data, payload_offset_at, e['off'] + payload)
    e['data'] = bytes(data)
    return pkg.save()


def texture_pixels(ua, ue):
    """(w, h, BGRA bytes) of a texture package made by make_texture (or the template)."""
    pkg = Package(ua, ue)
    props, tail = export_props(pkg, 0)
    w, h = struct.unpack('<ii', get(props, 'ImportedSize').value)
    i = tail.find(struct.pack('<Iii', 0x48, w * h * 4, w * h * 4))
    return w, h, tail[i + 20:i + 20 + w * h * 4]
