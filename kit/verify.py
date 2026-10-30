"""Post-build checks on a mod pak: packages parse, references resolve, audio offsets and chart indices are sane."""
import struct

from .pak import PakReader
from .uasset import Package, export_props, get, read_struct_array
from .song import CHART_ARRAYS


def verify(pak_path, base):
    mod = PakReader(pak_path)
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
                props, _ = export_props(pkg, i)
                cls = pkg.export_class(i)
                if cls == 'SoundWave':
                    j = e['data'].find(b'OggS')
                    _, count, size, off = struct.unpack_from('<IiiQ', e['data'], j - 20)
                    if off != e['off'] + j or blob[off:off + 4] != b'OggS' or count != size:
                        problems.append(f'{path}: bad audio payload header')
                if cls == 'ScoreAsset':
                    v = get(props, 'Beats').value
                    beats = struct.unpack_from('<%df' % struct.unpack_from('<i', v)[0], v, 4)
                    if any(b2 <= b1 for b1, b2 in zip(beats, beats[1:])): problems.append(f'{path}: beats not increasing')
                    for name, fields in CHART_ARRAYS.items():
                        for it in read_struct_array(pkg, get(props, name).value)[1]:
                            for f in fields:
                                if not 0 <= struct.unpack('<i', get(it, f).value)[0] < len(beats):
                                    problems.append(f'{path}: {name}.{f} out of range')
        except Exception as ex:
            problems.append(f'{path}: {ex!r}')
    return problems
