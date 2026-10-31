"""Minimal reader/writer for cooked UE 4.27 packages (.uasset + .uexp, versioned, tagged properties).

Only what the mod kit needs: name map, imports, exports, and top-level tagged properties.
Property values stay raw bytes unless a caller decodes them.
"""
import struct

TAG = 0x9E2A83C1


class Reader:
    def __init__(s, b, p=0):
        s.b, s.p = b, p

    def take(s, n):
        v = s.b[s.p:s.p + n]
        assert len(v) == n, 'unexpected end of data'
        s.p += n
        return v

    def i32(s): return struct.unpack('<i', s.take(4))[0]
    def u32(s): return struct.unpack('<I', s.take(4))[0]
    def i64(s): return struct.unpack('<q', s.take(8))[0]
    def u16(s): return struct.unpack('<H', s.take(2))[0]
    def f32(s): return struct.unpack('<f', s.take(4))[0]

    def fstr(s):
        n = s.i32()
        if n == 0: return ''
        if n < 0: return s.take(-n * 2)[:-2].decode('utf-16-le')
        return s.take(n)[:-1].decode('latin-1')


def fstr(v):
    if v == '': return struct.pack('<i', 0)
    try:
        return struct.pack('<i', len(v) + 1) + v.encode('ascii') + b'\0'
    except UnicodeEncodeError:
        e = v.encode('utf-16-le') + b'\0\0'
        return struct.pack('<i', -(len(e) // 2)) + e


class Package:
    """Summary fields are kept as an ordered list of (name, value) so writing mirrors reading."""

    def __init__(self, uasset, uexp):
        r = Reader(uasset)
        s = self.s = {}
        s['tag'] = r.u32(); assert s['tag'] == TAG
        s['legacy'] = r.i32(); assert s['legacy'] == -7, 'expected UE4.27 package'
        s['ue3'] = r.i32(); s['ue4'] = r.i32(); s['lic'] = r.i32()
        s['custom'] = [(r.take(16), r.i32()) for _ in range(r.i32())]
        s['total_header'] = r.i32()
        s['folder'] = r.fstr()
        s['flags'] = r.u32()
        assert s['flags'] & 0x80000000, 'expected cooked (FilterEditorOnly) package'
        s['name_count'] = r.i32(); s['name_off'] = r.i32()
        s['gather_count'] = r.i32(); s['gather_off'] = r.i32()
        s['export_count'] = r.i32(); s['export_off'] = r.i32()
        s['import_count'] = r.i32(); s['import_off'] = r.i32()
        s['depends_off'] = r.i32()
        s['softref_count'] = r.i32(); s['softref_off'] = r.i32()
        s['searchable_off'] = r.i32()
        s['thumb_off'] = r.i32()
        s['guid'] = r.take(16)
        s['generations'] = [(r.i32(), r.i32()) for _ in range(r.i32())]
        s['saved_ver'] = self._engine_ver(r)
        s['compat_ver'] = self._engine_ver(r)
        s['comp_flags'] = r.u32()
        assert r.i32() == 0, 'compressed chunks unsupported'
        s['pkg_source'] = r.u32()
        s['additional'] = [r.fstr() for _ in range(r.i32())]
        s['ar_off'] = r.i32()
        s['bulk_start'] = r.i64()
        s['worldtile_off'] = r.i32()
        s['chunk_ids'] = [r.i32() for _ in range(r.i32())]
        s['preload_count'] = r.i32(); s['preload_off'] = r.i32()
        assert r.p == s['name_off'], 'name map must follow summary'

        self.names, self.hashes = [], {}
        for _ in range(s['name_count']):
            n = r.fstr(); self.names.append(n); self.hashes[n] = r.take(4)  # the 4.27 loader ignores these
        self.rest = uasset[r.p:]  # imports, exports, depends, soft refs, asset registry, preload deps
        assert len(uasset) == s['total_header']

        r = Reader(uasset, s['import_off'])
        self.imports = []
        for _ in range(s['import_count']):
            self.imports.append(dict(cpkg=(r.i32(), r.i32()), cls=(r.i32(), r.i32()), outer=r.i32(), name=(r.i32(), r.i32())))

        self.exports = []
        r = Reader(uasset, s['export_off'])
        for _ in range(s['export_count']):
            raw = bytearray(r.take(104))
            size, off = struct.unpack_from('<qq', raw, 4 * 4 + 8 + 4)
            self.exports.append(dict(raw=raw, data=bytes(uexp[off - s['total_header']:off - s['total_header'] + size]), off=off))
        last = max((e['off'] + len(e['data']) for e in self.exports), default=s['total_header'])
        # Anything after the last export but before the trailing tag (e.g. end-of-file bulk data).
        self.tail = uexp[last - s['total_header']:-4]
        assert uexp[-4:] == struct.pack('<I', TAG)

    @staticmethod
    def _engine_ver(r):
        return (r.u16(), r.u16(), r.u16(), r.u32(), r.fstr())

    # --- names ---
    def name(self, idx, num=0):
        n = self.names[idx]
        return n if num == 0 else f'{n}_{num - 1}'

    def name_index(self, value, add=True):
        if value in self.names: return self.names.index(value)
        assert add, value
        self.names.append(value)
        return len(self.names) - 1

    def export_name(self, i):
        idx, num = struct.unpack_from('<ii', self.exports[i]['raw'], 16)
        return self.name(idx, num)

    def export_class(self, i):
        ci = struct.unpack_from('<i', self.exports[i]['raw'], 0)[0]
        return self.name(*self.imports[-ci - 1]['name']) if ci < 0 else '?'

    # --- write ---
    def save(self):
        s = self.s
        names = b''.join(fstr(n) + self.hashes.get(n, b'\0\0\0\0') for n in self.names)
        old_names_len = s['total_header'] - s['name_off'] - len(self.rest)
        delta = len(names) - old_names_len
        for k in ('gather_off', 'export_off', 'import_off', 'depends_off', 'softref_off', 'searchable_off',
                  'thumb_off', 'ar_off', 'worldtile_off', 'preload_off'):
            if s[k] > s['name_off']: s[k] += delta
        s['name_count'] = len(self.names)
        s['generations'] = [(len(self.exports), len(self.names))]
        s['total_header'] += delta

        rest = bytearray(self.rest)
        export_base = s['export_off'] - s['name_off'] - len(names)
        pos = s['total_header']
        for i, e in enumerate(self.exports):
            struct.pack_into('<qq', e['raw'], 4 * 4 + 8 + 4, len(e['data']), pos)
            rest[export_base + i * 104:export_base + (i + 1) * 104] = e['raw']
            e['off'] = pos
            pos += len(e['data'])
        if s['bulk_start'] > 0: s['bulk_start'] = pos  # bulk payloads (if any) live in the tail
        summary = self._summary()
        assert len(summary) == s['name_off']
        uasset = summary + names + bytes(rest)
        assert len(uasset) == s['total_header']
        uexp = b''.join(e['data'] for e in self.exports) + self.tail + struct.pack('<I', TAG)
        return uasset, uexp

    def _summary(self):
        s = self.s
        P = lambda f, *v: struct.pack('<' + f, *v)
        ev = lambda v: P('HHHI', *v[:4]) + fstr(v[4])
        out = P('Iiiii', s['tag'], s['legacy'], s['ue3'], s['ue4'], s['lic'])
        out += P('i', len(s['custom'])) + b''.join(g + P('i', v) for g, v in s['custom'])
        out += P('i', s['total_header']) + fstr(s['folder']) + P('I', s['flags'])
        out += P('13i', s['name_count'], s['name_off'], s['gather_count'], s['gather_off'],
                 s['export_count'], s['export_off'], s['import_count'], s['import_off'], s['depends_off'],
                 s['softref_count'], s['softref_off'], s['searchable_off'], s['thumb_off'])
        out += s['guid']
        out += P('i', len(s['generations'])) + b''.join(P('ii', *g) for g in s['generations'])
        out += ev(s['saved_ver']) + ev(s['compat_ver'])
        out += P('Ii', s['comp_flags'], 0) + P('I', s['pkg_source'])
        out += P('i', len(s['additional'])) + b''.join(fstr(a) for a in s['additional'])
        out += P('iqi', s['ar_off'], s['bulk_start'], s['worldtile_off'])
        out += P('i', len(s['chunk_ids'])) + b''.join(P('i', c) for c in s['chunk_ids'])
        out += P('ii', s['preload_count'], s['preload_off'])
        return out


# ---------------- tagged properties ----------------

class Prop:
    __slots__ = ('name', 'type', 'index', 'extra', 'guid', 'value')

    def __repr__(self): return f'<{self.name}:{self.type} {len(self.value)}b>'


def read_props(pkg, data, pos=0):
    """Parse a tagged property list ending in None. Returns (props, end_pos)."""
    r = Reader(data, pos)
    props = []
    while True:
        name = pkg.name(r.i32(), r.i32())
        if name == 'None': return props, r.p
        p = Prop()
        p.name = name
        p.type = pkg.name(r.i32(), r.i32())
        size = r.i32()
        p.index = r.i32()
        p.extra = read_tag_extra(pkg, r, p.type)
        p.guid = r.take(16) if r.take(1)[0] else None
        p.value = r.take(size)
        props.append(p)


def read_tag_extra(pkg, r, t):
    if t == 'StructProperty': return (pkg.name(r.i32(), r.i32()), r.take(16))
    if t == 'BoolProperty': return r.take(1)[0]
    if t in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty'): return pkg.name(r.i32(), r.i32())
    if t == 'MapProperty': return (pkg.name(r.i32(), r.i32()), pkg.name(r.i32(), r.i32()))
    return None


def fname(pkg, value):
    """Encode a name string as (index, number), splitting a numeric suffix the way FName does ("X_3" = X #4)."""
    base, _, n = value.rpartition('_')
    if value not in pkg.names and base and n.isdigit() and (n == '0' or n[0] != '0'):
        return struct.pack('<ii', pkg.name_index(base), int(n) + 1)
    return struct.pack('<ii', pkg.name_index(value), 0)


def prop(name, type, value, extra=None):
    """A new top-level/struct property (no array index, no property GUID)."""
    p = Prop()
    p.name, p.type, p.index, p.extra, p.guid, p.value = name, type, 0, extra, None, value
    return p


def write_tag_extra(pkg, t, extra):
    if t == 'StructProperty': return fname(pkg, extra[0]) + extra[1]
    if t == 'BoolProperty': return bytes([extra])
    if t in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty'): return fname(pkg, extra)
    if t == 'MapProperty': return fname(pkg, extra[0]) + fname(pkg, extra[1])
    return b''


def write_props(pkg, props):
    out = b''
    for p in props:
        out += fname(pkg, p.name) + fname(pkg, p.type) + struct.pack('<ii', len(p.value), p.index)
        out += write_tag_extra(pkg, p.type, p.extra)
        out += (b'\1' + p.guid) if p.guid else b'\0'
        out += p.value
    return out + fname(pkg, 'None')


def get(props, name):
    return next((p for p in props if p.name == name), None)


def items(pkg, props, name):
    """Elements (property lists) of the struct array property `name`; [] if there is none."""
    p = get(props, name)
    return read_struct_array(pkg, p.value)[1] if p else []


def int_of(item, name): return struct.unpack('<i', get(item, name).value)[0]
def name_of(pkg, item, name): return pkg.name(*struct.unpack('<ii', get(item, name).value))


def names_of(pkg, item, name):
    v = get(item, name).value
    return tuple(pkg.name(*struct.unpack_from('<ii', v, 4 + 8 * i)) for i in range(struct.unpack_from('<i', v)[0]))


def floats_of(props, name):
    """A float array property (e.g. a chart's Beats grid) as a tuple."""
    v = get(props, name).value
    return struct.unpack_from('<%df' % struct.unpack_from('<i', v)[0], v, 4)


def read_struct_array(pkg, value):
    """ArrayProperty<StructProperty> value -> (inner tag info, [prop lists]). Elements must be tagged structs."""
    r = Reader(value)
    n = r.i32()
    inner_name = pkg.name(r.i32(), r.i32())
    assert pkg.name(r.i32(), r.i32()) == 'StructProperty'
    r.i32(); r.i32()
    struct_name = pkg.name(r.i32(), r.i32()); sguid = r.take(16)
    assert r.take(1)[0] == 0
    items = []
    p = r.p
    for _ in range(n):
        props, p = read_props(pkg, value, p)
        items.append(props)
    assert p == len(value)
    return (inner_name, struct_name, sguid), items


def write_struct_array(pkg, info, items):
    inner_name, struct_name, sguid = info
    body = b''.join(write_props(pkg, it) for it in items)
    return (struct.pack('<i', len(items)) + fname(pkg, inner_name) + fname(pkg, 'StructProperty')
            + struct.pack('<ii', len(body), 0) + fname(pkg, struct_name) + sguid + b'\0' + body)


def export_props(pkg, i):
    """Top-level props of export i, plus trailing native bytes after the None terminator."""
    data = pkg.exports[i]['data']
    props, end = read_props(pkg, data)
    return props, data[end:]


def set_export_props(pkg, i, props, trailing):
    pkg.exports[i]['data'] = write_props(pkg, props) + trailing
