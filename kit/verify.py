"""Post-build checks on a mod pak: packages parse and round-trip, references resolve, audio payloads, charts and
animation curves are well-formed."""
import struct

from .pak import PakReader
from .uasset import Package, Reader, export_props, get, read_props, read_struct_array

INDEX_FIELDS = {'ScoreBeats': ('BeatIndex',), 'ScoreCues': ('BeatIndex',), 'ScoreInstruments': ('BeatIndexBegin',),
                'ScoreDynamics': ('BeatIndexBegin', 'BeatIndexEnd'),
                'CameraAnchorOverrides': ('BeatIndexBegin', 'BeatIndexEnd')}


def _check_chart(pkg, props):
    v = get(props, 'Beats').value
    beats = struct.unpack_from('<%df' % struct.unpack_from('<i', v)[0], v, 4)
    if any(b2 <= b1 for b1, b2 in zip(beats, beats[1:])): yield 'beats not increasing'
    last = 0.0
    for name, fields in INDEX_FIELDS.items():
        p = get(props, name)
        for it in (read_struct_array(pkg, p.value)[1] if p else []):
            idx = [struct.unpack('<i', get(it, f).value)[0] for f in fields if get(it, f)]
            if any(not 0 <= x < len(beats) for x in idx): yield f'{name} index out of range'
            if len(idx) == 2 and idx[0] > idx[1]: yield f'{name} span ends before it starts'
            if name in ('ScoreBeats', 'ScoreCues', 'ScoreDynamics') and idx and max(idx) < len(beats):
                last = max(last, beats[max(idx)])
            if name == 'ScoreBeats':
                tokens, kind = get(it, 'Tokens').value[4:], get(it, 'TokenType').value[0]
                # One token = Normal/Low gesture; two (two hands) or three tokens are always accents.
                if not 1 <= len(tokens) <= 3 or max(tokens) > 5 or (kind == 2) != (len(tokens) > 1) or kind > 2:
                    yield f'invalid gesture {list(tokens)} type {kind}'
    applause = get(props, 'ApplauseTime')
    # the concert ends at the applause: base songs leave >= 0.8 s after the last scored event, 0.4 s lost the cut-off
    if applause and last + 0.75 > struct.unpack('<f', applause.value)[0]: yield 'cut-off too close to the applause'


def _check_curve(pkg, props):
    fc = get(props, 'FloatCurve')
    keys = get(read_props(pkg, fc.value)[0], 'Keys') if fc else None
    if keys:
        n = struct.unpack_from('<i', keys.value)[0]
        times = [struct.unpack_from('<f', keys.value, len(keys.value) - 27 * (n - k) + 3)[0] for k in range(n)]
        if any(b < a for a, b in zip(times, times[1:])): yield 'curve keys out of order'  # equal times = steps, as in the base game


def _check_texture(pkg, e, tail, blob):
    """Mip payload offsets point at the inline pixels; the skip offset points at the closing None FName."""
    r = Reader(tail)
    r.take(20)
    skip = r.i64()
    r.take(12); r.fstr(); r.i32()
    for _ in range(r.i32()):
        r.take(12)  # bCooked, bulk flags, element count
        size, off = r.i32(), r.i64()
        if blob[off:off + size] != tail[r.p:r.p + size]: yield 'texture payload offset wrong'
        r.take(size + 12)
    if pkg.name(*struct.unpack_from('<ii', blob, skip)) != 'None' or skip != e['off'] + len(e['data']) - 8:
        yield 'texture skip offset wrong'


def verify(pak_path, base):
    mod = PakReader(pak_path)
    try:
        return _verify(mod, base)
    finally:
        mod.f.close()  # Windows can't replace or delete the pak while it is open


def _verify(mod, base):
    known = {k[len('Maestro/Content/'):-7] for r in (mod, base) for k in r.files
             if k.startswith('Maestro/Content/') and k.endswith('.uasset')}
    problems = []
    for path in sorted(k for k in mod.files if k.endswith('.uasset')):
        ua, ue = mod.read(path), mod.read(path[:-7] + '.uexp')
        try:
            pkg = Package(ua, ue)
            if pkg.save() != (ua, ue): problems.append(f'{path}: does not round-trip')
            for n in pkg.names:  # package paths and soft object paths must point at something that exists
                if n.startswith('/Game/') and n.split('.')[0][len('/Game/'):] not in known:
                    problems.append(f'{path}: missing reference {n}')
            blob = ua + ue
            for i, e in enumerate(pkg.exports):
                props, tail = export_props(pkg, i)
                cls = pkg.export_class(i)
                if cls == 'Texture2D':
                    problems += sorted({f'{path}: {p}' for p in _check_texture(pkg, e, tail, blob)})
                if cls == 'SoundWave':
                    j = e['data'].find(b'OggS')
                    _, count, size, off = struct.unpack_from('<IiiQ', e['data'], j - 20)
                    if off != e['off'] + j or blob[off:off + 4] != b'OggS' or count != size:
                        problems.append(f'{path}: bad audio payload header')
                found = _check_chart(pkg, props) if cls == 'ScoreAsset' else _check_curve(pkg, props) if cls == 'CurveFloat' else ()
                problems += sorted({f'{path}: {p}' for p in found})
        except Exception as ex:
            problems.append(f'{path}: {ex!r}')
    return problems
