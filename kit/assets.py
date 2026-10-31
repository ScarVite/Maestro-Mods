"""Edits to the template's cooked packages: audio, loudness, musician animation curves, the chart, texts, image
references, and the game's track list. Byte layouts are described in TECHNICAL.md section 4."""
import bisect, hashlib, math, struct

from .chart import COUNT_IN
from .uasset import (Package, Reader, export_props, fname, fstr, get, prop, read_props, set_export_props, write_props,
                     write_struct_array)

TRACK_LIST = 'Maestro/Content/LEVEL/Teatro/DA_Tracks'
UNKNOWN_COMPOSER = '/Game/UI/Book/Textures/TRACK_LORE/COMPOSER/T_Unknown_Wellerman.T_Unknown_Wellerman'
STRUCTS = {'ScoreBeats': 'ScoreBeat', 'ScoreCues': 'ScoreCue', 'ScoreDynamics': 'ScoreDynamics',
           'ScoreInstruments': 'ScoreInstrument', 'CameraAnchorOverrides': 'CameraAnchorOverride'}


def invariant_text(s):
    """FText without string-table/localisation history (HistoryType None, culture invariant)."""
    return struct.pack('<IbI', 2, -1, 1) + fstr(s)


def set_float(props, name, v):
    p = get(props, name)
    if p: p.value = struct.pack('<f', v)


def set_int(props, name, v):
    p = get(props, name)
    if p: p.value = struct.pack('<i', v)


def replace_sound(pkg, i, ogg, samples, channels):
    props, tail = export_props(pkg, i)
    r = Reader(tail)
    assert r.i32() == 0 and r.i32() == 1 and r.i32() == 1, 'unexpected SoundWave layout'
    r.take(8)  # format name (OGG...)
    head = tail[:r.p]
    flags = r.u32()
    assert flags & 0x40, 'expected inline audio payload'
    set_float(props, 'Duration', samples / 48000)
    set_float(props, 'TotalSamples', float(samples))
    set_int(props, 'NumChannels', channels)
    set_int(props, 'SampleRate', 48000)
    guid = hashlib.md5(ogg).digest()  # fresh CompressedDataGuid so no cached decode of the template is reused
    set_export_props(pkg, i, props, head + struct.pack('<IiiQ', flags, len(ogg), len(ogg), 0) + ogg + guid)


def fix_bulk_offsets(pkg):
    """Inline audio payloads store their absolute file offset; patch it once the layout is known."""
    for e in pkg.exports:
        i = e['data'].find(b'OggS')
        if i > 20 and struct.unpack_from('<I', e['data'], i - 20)[0] & 0x40:
            e['data'] = e['data'][:i - 8] + struct.pack('<Q', e['off'] + i) + e['data'][i:]


def replace_loudness(pkg, i, times, energy, duration):
    props, tail = export_props(pkg, i)
    r = Reader(tail)
    r.i32(); r.f32(); flag = r.i32()
    old_max = 0.0
    for _ in range(r.i32()):
        key, n = r.i32(), r.i32()
        rows = r.take(16 * n)
        if key == -1: old_max = max(struct.unpack_from('<f', rows, 16 * k + 8)[0] for k in range(n))
    channels = {0: energy[0], 1: energy[1], -1: [a + b for a, b in zip(*energy)]}
    scale = old_max / (max(channels[-1]) or 1.0)  # keep the game's energy scale
    db = lambda e: 10 * math.log10(e) if e > 0 else float('-inf')
    out, intervals = struct.pack('<ifi', 0, duration, flag) + struct.pack('<i', 3), b''
    for key in (-1, 0, 1):
        es = [e * scale for e in channels[key]]
        out += struct.pack('<ii', key, len(es)) + b''.join(struct.pack('<ifff', key, t, e, db(e)) for t, e in zip(times, es))
        intervals += struct.pack('<iff', key, min(map(db, es)), max(map(db, es)))
    set_float(props, 'DurationInSeconds', duration)
    set_export_props(pkg, i, props, out + struct.pack('<i', 3) + intervals)


def soft_ref(pkg, props, name, path):
    if path and get(props, name): get(props, name).value = fname(pkg, path) + fstr('')


def edit_texts(props, song, mapping):
    for p_name, key in mapping.items():
        p = get(props, p_name)
        if p: p.value = invariant_text(str(song.get(key) or ''))


def curve_keys(pkg, i=0):
    """[(time, value)] of a CurveFloat's keys (RichCurveKey: 3 bytes modes, then time, value, tangents)."""
    props, _ = export_props(pkg, i)
    v = get(read_props(pkg, get(props, 'FloatCurve').value)[0], 'Keys').value
    return [struct.unpack_from('<ff', v, 53 + 27 * k + 3) for k in range(struct.unpack_from('<i', v)[0])]


def set_curve(pkg, i, keys):
    """Replace a CurveFloat's keys with linear keys [(time, value)]."""
    props, tail = export_props(pkg, i)
    fc = get(props, 'FloatCurve')
    sub, end = read_props(pkg, fc.value)
    k = get(sub, 'Keys')
    head = k.value[4:53]  # inner struct tag of the Keys array; its size field is head[16:20]
    body = b''.join(struct.pack('<BBB6f', 0, 0, 0, t, v, 0, 0, 0, 0) for t, v in keys)
    k.value = struct.pack('<i', len(keys)) + head[:16] + struct.pack('<i', len(body)) + head[20:] + body
    fc.value = write_props(pkg, sub) + fc.value[end:]
    set_export_props(pkg, i, props, tail)


def make_warp(old, old_cut, new, new_cut):
    """Template time -> new time: the template's beat grid mapped proportionally onto the new one."""
    def frac(grid, t):
        i = min(max(bisect.bisect_right(grid, t) - 1, 0), len(grid) - 2)
        return i + (t - grid[i]) / max(1e-6, grid[i + 1] - grid[i])

    def at(grid, x):
        i = min(max(int(math.floor(x)), 0), len(grid) - 2)
        return grid[i] + (x - i) * (grid[i + 1] - grid[i])

    scale = (new_cut - COUNT_IN) / max(1, old_cut - COUNT_IN)
    return lambda t: at(new, min(frac(old, t), COUNT_IN) + max(0.0, frac(old, t) - COUNT_IN) * scale)


def warp_curve(pkg, i, warp):
    """Move every key of a musician animation curve so the musicians play along with the new beats."""
    props, tail = export_props(pkg, i)
    fc = get(props, 'FloatCurve')
    if not fc: return
    sub, end = read_props(pkg, fc.value)
    keys = get(sub, 'Keys')
    if not keys: return
    v = bytearray(keys.value)
    n = struct.unpack_from('<i', v)[0]
    start = len(v) - 27 * n  # RichCurveKey: 3 bytes modes + time, value, 2 x (tangent, weight)
    if n == 0 or start != 53: return
    for k in range(n):
        o = start + 27 * k + 3
        t, val, at, atw, lt, ltw = struct.unpack_from('<6f', v, o)
        s = (warp(t + 0.01) - warp(t - 0.01)) / 0.02 or 1.0
        struct.pack_into('<6f', v, o, warp(t), val, at / s, atw, lt / s, ltw)
    keys.value = bytes(v)
    fc.value = write_props(pkg, sub) + fc.value[end:]
    set_export_props(pkg, i, props, tail)


def write_chart(pkg, i, ch, t, info, flat):
    props, tail = export_props(pkg, i)
    I = lambda n, v: prop(n, 'IntProperty', struct.pack('<i', v))
    N = lambda n, v: prop(n, 'NameProperty', fname(pkg, v))

    def dynamic(typ, b, e):
        anchor, musicians = info['dyn'][typ]
        return [prop('DynamicsType', 'EnumProperty', fname(pkg, 'EDynamicsType::' + typ), 'EDynamicsType'),
                N('Instrument', anchor),
                prop('MusicianIds', 'ArrayProperty',
                     struct.pack('<i', len(musicians)) + b''.join(fname(pkg, x) for x in musicians), 'NameProperty'),
                I('BeatIndexBegin', b), I('BeatIndexEnd', e)]

    arrays = {
        'ScoreBeats': [[I('BeatIndex', b), prop('Tokens', 'ArrayProperty', struct.pack('<i', len(s)) + bytes(s), 'ByteProperty'),
                        prop('TokenType', 'ByteProperty', bytes([k]), 'None')] for b, s, k in ch['tokens']],
        'ScoreDynamics': [dynamic(*d) for d in ch['dynamics'] if d[0] in info['dyn']],
        'ScoreInstruments': [[I('BeatIndexBegin', b), N('Instrument', a)] for b, a in ch['flat_anchors' if flat else 'anchors']],
        'ScoreCues': [[I('BeatIndex', b), N('Instrument', n)] for b, n in ch['cues']],
    }
    if flat:
        arrays['CameraAnchorOverrides'] = [[I('AnchorIndex', a), I('BeatIndexBegin', b), I('BeatIndexEnd', e)]
                                           for a, b, e in ch['camera']]
    for name, entries in arrays.items():
        value = write_struct_array(pkg, (name, STRUCTS[name], bytes(16)), entries)
        p = get(props, name)
        if p: p.value = value
        else: props.append(prop(name, 'ArrayProperty', value, 'StructProperty'))
    grid = t['grid']
    get(props, 'Beats').value = struct.pack('<i', len(grid)) + struct.pack(f'<{len(grid)}f', *grid)
    set_float(props, 'ApplauseTime', t['applause'])
    set_export_props(pkg, i, props, tail)


def track_list_override(reader, song_ids):
    """The base game's track list with the custom songs appended."""
    pkg = Package(reader.read(TRACK_LIST + '.uasset'), reader.read(TRACK_LIST + '.uexp'))
    props, tail = export_props(pkg, 0)
    p = get(props, 'TrackAssets')
    n = struct.unpack_from('<i', p.value)[0]
    extra = b''.join(struct.pack('<ii', pkg.name_index(f'/Game/Mods/{s}/DA_Track_{s}.DA_Track_{s}'), 0) + fstr('')
                     for s in song_ids)
    p.value = struct.pack('<i', n + len(song_ids)) + p.value[4:] + extra
    set_export_props(pkg, 0, props, tail)
    ua, ue = pkg.save()
    return {TRACK_LIST + '.uasset': ua, TRACK_LIST + '.uexp': ue}
