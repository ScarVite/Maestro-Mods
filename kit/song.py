"""Builds one custom song: clone a base-game song (the template), then swap in the audio, a chart generated from
the music, musician animations warped onto the new beats, and the song's texts."""
import bisect, hashlib, json, math, os, re, statistics, struct, unicodedata, zipfile
from collections import Counter
from pathlib import Path

from . import audio, chart, texture
from .uasset import (Package, Reader, export_props, fname, fstr, get, prop, read_props, read_struct_array,
                     set_export_props, write_props, write_struct_array)

DEFAULT_TEMPLATE = 'Dvorak_FromTheNewWorld'
TRACK_LIST = 'Maestro/Content/LEVEL/Teatro/DA_Tracks'
UNKNOWN_COMPOSER = '/Game/UI/Book/Textures/TRACK_LORE/COMPOSER/T_Unknown_Wellerman.T_Unknown_Wellerman'
COUNT_IN = chart.COUNT_IN
AUDIO_EXT = {'.flac', '.mp3', '.ogg', '.wav', '.m4a', '.opus', '.aac', '.wma', '.aif', '.aiff'}
IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.webp')
IMAGES = {'cover': ('cover', 512, 512), 'composer': ('composer_image', 256, 307)}  # kind: (json key, size like the game's)
KIT_HASH = hashlib.sha1(b''.join(p.read_bytes() for p in sorted(Path(__file__).parent.glob('*.py')))).hexdigest()
STRUCTS = {'ScoreBeats': 'ScoreBeat', 'ScoreCues': 'ScoreCue', 'ScoreDynamics': 'ScoreDynamics',
           'ScoreInstruments': 'ScoreInstrument', 'CameraAnchorOverrides': 'CameraAnchorOverride'}


# ---------------- song settings ----------------

def valid_id(sid):
    # FName would split a trailing "_<number>" off, so ids must not end like that.
    return bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,47}', sid)) and not re.search(r'_\d+$', sid)


def make_id(*texts):
    """CamelCase ASCII id from the first text that has letters or digits."""
    for t in texts:
        words = re.findall(r'[A-Za-z0-9]+', unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode())
        sid = ''.join(w[:1].upper() + w[1:] for w in words)[:40]
        if sid: return sid if sid[0].isalpha() else 'Song' + sid
    return 'Song' + hashlib.sha1(texts[-1].encode()).hexdigest()[:8]


def make_song(audio_path, cfg, base, own_folder=False):
    """Song settings from song.json / sidecar json, falling back to the audio file's tags.
    `own_folder`: the song has a folder of its own, so generic image names (cover.jpg) belong to it."""
    audio_path = Path(audio_path).resolve()
    if not audio_path.exists(): raise SystemExit(f'audio file not found: {audio_path}')
    tg = audio.tags(audio_path)
    title = cfg.get('title') or tg.get('title') or audio_path.stem
    song = dict(cfg)
    song.update(
        audio=audio_path, base=Path(base), own_folder=own_folder, duration=tg['duration'], title=title,
        composer=cfg.get('composer') or tg.get('composer') or tg.get('artist') or tg.get('album_artist') or 'Unknown',
        year=str(cfg.get('year') or (tg.get('date') or tg.get('year') or '')[:4]),
        description=cfg.get('description') or (f'From "{tg["album"]}".' if tg.get('album') else ''),
        composer_description=cfg.get('composer_description', ''),
        id=cfg.get('id') or make_id(title, audio_path.stem))
    if not valid_id(song['id']):
        raise SystemExit(f'{audio_path.name}: id "{song["id"]}" must be letters/digits/underscores, start with a letter, '
                         f'be at most 48 characters and not end in _<number>')
    if song['duration'] < 30: raise SystemExit(f'{audio_path.name}: too short ({song["duration"]:.0f} s, need 30 s)')
    return song


def image_source(song, kind):
    """Image for 'cover' or 'composer': json setting, else an image named like the audio (cover) or
    '<audio name>.composer.jpg', else cover.jpg / folder.jpg / composer.jpg in the song's own folder,
    else (cover only) the audio file itself for its embedded album art. None = keep the default."""
    key = IMAGES[kind][0]
    if song.get(key):
        path = song['base'] / song[key]
        if not path.exists(): raise SystemExit(f'{key} not found: {path}')
        return path
    folder, stem = song['audio'].parent, song['audio'].stem
    names = [stem] if kind == 'cover' else [stem + '.composer']
    if song.get('own_folder'): names += ['cover', 'folder'] if kind == 'cover' else ['composer']
    for name in names:
        for ext in IMAGE_EXT:
            if (folder / (name + ext)).exists(): return folder / (name + ext)
    return song['audio'] if kind == 'cover' else None


# ---------------- timeline ----------------

def plan_timeline(song, analysis, build):
    """Beat times (original audio time), grid resolution, count-in spacing and the silence to prepend."""
    (build / 'beats_detected.txt').write_text(''.join(f'{b:.3f}\n' for b in analysis['beats']))
    beats = analysis['beats']
    if song.get('beats_file'):
        beats = sorted(float(x) for x in (song['base'] / song['beats_file']).read_text().split())
    if len(beats) < 16: raise SystemExit(f'{song["audio"].name}: only {len(beats)} beats found')
    period = statistics.median(b - a for a, b in zip(beats, beats[1:]))
    g = 2 if period >= 0.45 else 1  # half-beat grid up to 133 BPM so Expert can subdivide busy bars (base: >= 0.28 s apart)
    count_in = period if period >= 0.45 else 2 * period  # base-game count-ins are 0.5-0.8 s apart
    return dict(beats=list(beats), period=period, g=g, count_in=count_in, pad=max(0.0, COUNT_IN * count_in - beats[0]))


def finish_timeline(t, times, energy):
    """Cut beat = where the sound ends; game grid = count-in + beats (+ half beats) + tail."""
    total = [l + r for l, r in zip(*energy)]
    peak = max(total)
    end = max((times[i] for i, e in enumerate(total) if e > peak * 1e-4), default=times[-1]) - t['pad']  # -40 dB
    beats = t['beats']
    p_end = statistics.median(b - a for a, b in zip(beats[-9:], beats[-8:]))
    while beats[-1] < end - 0.5 * p_end:
        beats.append(beats[-1] + p_end)
    cut = next(j for j, b in enumerate(beats) if b >= end - 0.5 * p_end)
    beats = beats[:cut + 1] + [beats[cut] + p_end * (k + 1) for k in range(16 // t['g'])]
    grid = [beats[0] + t['pad'] - t['count_in'] * (COUNT_IN - k) for k in range(COUNT_IN)]
    for a, b in zip(beats, beats[1:] + [beats[-1] + p_end]):
        grid.append(a + t['pad'])
        if t['g'] == 2: grid.append((a + b) / 2 + t['pad'])
    t.update(beats=beats, cut=cut, grid=grid, applause=end + t['pad'] + 0.3, sound_end=end)


# ---------------- template ----------------

def _items(pkg, props, name):
    p = get(props, name)
    return read_struct_array(pkg, p.value)[1] if p else []


def _int(it, n): return struct.unpack('<i', get(it, n).value)[0]
def _name(pkg, it, n): return pkg.name(*struct.unpack('<ii', get(it, n).value))


def _names(pkg, it, n):
    v = get(it, n).value
    return tuple(pkg.name(*struct.unpack_from('<ii', v, 4 + 8 * i)) for i in range(struct.unpack_from('<i', v)[0]))


def template_info(pkgs):
    """What the generator needs from the template: section names, anchors, dynamics musicians, camera, beat grid."""
    info = dict(cue_names=Counter(), anchors=Counter(), camera=set(), grids={}, main_wave=None)
    protos = {}
    for path, pkg in pkgs.items():
        for i in range(len(pkg.exports)):
            cls = pkg.export_class(i)
            if cls == 'SoundWave' and '/ScoreSoundAsset/' in path and '/FailMode' not in path:
                info['main_wave'] = (pkg, i)
            if cls != 'ScoreAsset': continue
            props, _ = export_props(pkg, i)
            for it in _items(pkg, props, 'ScoreCues'): info['cue_names'][_name(pkg, it, 'Instrument')] += 1
            for it in _items(pkg, props, 'ScoreInstruments'): info['anchors'][_name(pkg, it, 'Instrument')] += 1
            for it in _items(pkg, props, 'CameraAnchorOverrides'): info['camera'].add(_int(it, 'AnchorIndex'))
            cuts = []
            for it in _items(pkg, props, 'ScoreDynamics'):
                typ = _name(pkg, it, 'DynamicsType').split('::')[-1]
                protos.setdefault(typ, Counter())[(_name(pkg, it, 'Instrument'), _names(pkg, it, 'MusicianIds'))] += 1
                if typ == 'Cut': cuts.append(_int(it, 'BeatIndexBegin'))
            v = get(props, 'Beats').value
            grid = struct.unpack_from('<%df' % struct.unpack_from('<i', v)[0], v, 4)
            info['grids'][path] = (list(grid), max(cuts) if cuts else len(grid) - 1)
    expert = [p for p in info['grids'] if p.endswith('_Expert') and '/FlatScreen/' not in p]
    info['grid'], info['cut'] = info['grids'][(expert or sorted(info['grids']))[0]]
    everything = sum(protos.values(), Counter())  # for dynamics types the template never uses
    info['dyn'] = {t: (protos.get(t) or everything).most_common(1)[0][0]
                   for t in ('Crescendo', 'Decrescendo', 'Sustain', 'Contain', 'Cut')} if everything else {}
    info['anchor'] = 'Score_400_90' if 'Score_400_90' in info['anchors'] else \
        (info['anchors'].most_common(1) or [('Score_400_90', 0)])[0][0]
    info['camera'] = sorted(info['camera'])
    return info


# ---------------- per-asset edits ----------------

def invariant_text(s):
    """FText without string-table/localisation history (HistoryType None, culture invariant)."""
    return struct.pack('<IbI', 2, -1, 1) + fstr(s)


def set_float(props, name, v):
    p = get(props, name)
    if p: p.value = struct.pack('<f', v)


def set_int(props, name, v):
    p = get(props, name)
    if p: p.value = struct.pack('<i', v)


def wave_ogg(pkg, i):
    d = pkg.exports[i]['data']
    j = d.find(b'OggS')
    return d[j:j + struct.unpack_from('<i', d, j - 16)[0]]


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
        'ScoreInstruments': [[I('BeatIndexBegin', b), N('Instrument', a)] for b, a in ch['anchors']],
        'ScoreCues': [[I('BeatIndex', b), N('Instrument', n)] for b, n in ch['cues']],
    }
    if flat:
        arrays['CameraAnchorOverrides'] = [[I('AnchorIndex', a), I('BeatIndexBegin', b), I('BeatIndexEnd', e)]
                                           for a, b, e in ch['camera']]
    for name, items in arrays.items():
        value = write_struct_array(pkg, (name, STRUCTS[name], bytes(16)), items)
        p = get(props, name)
        if p: p.value = value
        else: props.append(prop(name, 'ArrayProperty', value, 'StructProperty'))
    grid = t['grid']
    get(props, 'Beats').value = struct.pack('<i', len(grid)) + struct.pack(f'<{len(grid)}f', *grid)
    set_float(props, 'ApplauseTime', t['applause'])
    set_export_props(pkg, i, props, tail)


# ---------------- build ----------------

def cache_key(reader, song):
    a = song['audio'].stat()
    beats = song['base'] / song['beats_file'] if song.get('beats_file') else None
    images = [(str(p), p.stat().st_mtime_ns) for p in map(lambda k: image_source(song, k), IMAGES) if p and p != song['audio']]
    parts = [KIT_HASH, {k: str(v) for k, v in song.items()}, a.st_size, a.st_mtime_ns, images,
             beats.read_text() if beats and beats.exists() else '', os.fstat(reader.f.fileno()).st_size]
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def build_song(reader, song, build):
    """Returns {pak path: bytes} for one song. Results are cached in build/ until the song or the kit changes."""
    build.mkdir(parents=True, exist_ok=True)
    T, sid = song.get('template') or DEFAULT_TEMPLATE, song['id']
    key, cache = cache_key(reader, song), build / 'assets.zip'
    if cache.exists() and (build / 'cache_key.txt').exists() and (build / 'cache_key.txt').read_text() == key:
        print(f'[{sid}] unchanged, using cached build')
        with zipfile.ZipFile(cache) as z:
            return {n: z.read(n) for n in z.namelist()}

    paths = sorted(k for k in reader.files if k.startswith(f'Maestro/Content/Scores/{T}/')
                   or k.startswith(f'Maestro/Content/Scores/AllTracks_Preview/PREVIEW_{T}.'))
    if not any(k.endswith(f'/DA_Track_{T}.uasset') for k in paths):
        raise SystemExit(f'template "{T}" not found in the game files (run "templates" to list them)')
    pkgs = {k[:-7]: Package(reader.read(k), reader.read(k[:-7] + '.uexp')) for k in paths if k.endswith('.uasset')}
    info = template_info(pkgs)

    def rename(s):
        if s.startswith('/Game/'):  # only the template's own assets move; shared assets keep their paths
            if s.startswith((f'/Game/Scores/{T}/', f'/Game/Scores/AllTracks_Preview/PREVIEW_{T}')):
                s = s.replace(T, sid).replace(f'/Game/Scores/AllTracks_Preview/', f'/Game/Mods/{sid}/')
                s = s.replace(f'/Game/Scores/{sid}/', f'/Game/Mods/{sid}/')
            return s
        if s.startswith(('Achievements.', 'Leaderboard.')) and T in s:
            return 'None'  # keep custom songs away from Steam achievements/leaderboards
        return s.replace(T, sid)

    def rename_rel(path):  # 'Maestro/Content/...' pak path <-> '/Game/...' package path
        return 'Maestro/Content/' + rename('/Game/' + path[len('Maestro/Content/'):])[len('/Game/'):]

    print(f'[{sid}] analysing "{song["audio"].name}"')
    analysis = audio.analyse(song['audio'], song.get('bpm_hint'))
    t = plan_timeline(song, analysis, build)

    (build / 'template.ogg').write_bytes(wave_ogg(*info['main_wave']))
    target, _ = audio.loudness_stats(build / 'template.ogg')
    have, peak = audio.loudness_stats(song['audio'])
    gain = 0.0
    if target is not None and have is not None:  # match the template's loudness without clipping
        gain = max(-20.0, min(20.0, target - have, -1.0 - peak if peak is not None else 20.0))
    print(f'[{sid}] encoding audio ({gain:+.1f} dB to match "{T}")')
    main, main_n = audio.encode_ogg(song['audio'], build / 'main.ogg', t['pad'], gain_db=gain)
    fail, fail_n = audio.encode_ogg(song['audio'], build / 'fail.ogg', t['pad'], gain_db=gain, extra_filter='vibrato=f=4:d=0.6')
    pstart = song.get('preview_start')
    pstart = max(0.0, min(float(song['duration'] / 3 if pstart is None else pstart), song['duration'] - 12))
    prev, prev_n = audio.encode_ogg(song['audio'], build / 'preview.ogg', start=pstart, length=12, mono=True, gain_db=gain,
                                    extra_filter='afade=t=in:d=0.5,afade=t=out:st=10.5:d=1.5')
    times, energy, _ = audio.loudness(build / 'main.ogg')
    finish_timeline(t, times, energy)

    m = chart.Music(analysis, t['beats'])
    charts, meta = chart.make_charts(m, t['g'], t['cut'], info, song.get('meter'), song.get('downbeat'))
    print(f'[{sid}] {60 / t["period"]:.0f} BPM, {meta["meter"]}/4, music ends at {t["sound_end"]:.1f} s')
    for diff, ch in charts.items():
        print(f'    {diff:<7} {chart.summary(ch)}')
    audio.click_track(t['beats'][:t['cut'] + 1], meta['downbeats'], song['duration'], build / 'clicks.wav')
    audio.run(['-i', str(song['audio']), '-i', str(build / 'clicks.wav'), '-filter_complex',
               '[0:a]aformat=channel_layouts=mono,aresample=%d[m];[m][1:a]amix=inputs=2:duration=first:normalize=0' % audio.RATE,
               '-c:a', 'libvorbis', '-q:a', '3', str(build / 'beat_check.ogg')])
    (build / 'clicks.wav').unlink()
    warp = make_warp(info['grid'], info['cut'], t['grid'], COUNT_IN + t['cut'] * t['g'])

    out, images = {}, {}
    base_tex = reader.read(texture.TEMPLATE + '.uasset'), reader.read(texture.TEMPLATE + '.uexp')
    for kind, (_, w, h) in IMAGES.items():  # custom cover / composer portrait as uncompressed textures
        src = image_source(song, kind)
        pixels = audio.image_bgra(src, w, h) if src else None
        if not pixels: continue
        tex = f'/Game/Mods/{sid}/T_{sid}_{kind.title()}'
        out[f'Maestro/Content/{tex[6:]}.uasset'], out[f'Maestro/Content/{tex[6:]}.uexp'] = texture.make_texture(*base_tex, tex, pixels, w, h)
        images[kind] = f'{tex}.{tex.rsplit("/", 1)[1]}'
        audio.save_png(pixels, w, h, build / f'{kind}.png')
        print(f'[{sid}] {kind}: {"album art embedded in the audio file" if src == song["audio"] else src.name}')
    for path, pkg in pkgs.items():
        pkg.names = [rename(n) for n in pkg.names]
        new_pkg = rename('/Game/' + path[len('Maestro/Content/'):])
        pkg.s['guid'] = hashlib.md5(new_pkg.encode()).digest()
        for i in range(len(pkg.exports)):
            cls = pkg.export_class(i)
            if cls == 'SoundWave':
                if '/PREVIEW_' in new_pkg: replace_sound(pkg, i, prev, prev_n, 1)
                elif '/FailMode' in new_pkg: replace_sound(pkg, i, fail, fail_n, 2)
                else: replace_sound(pkg, i, main, main_n, 2)
            elif cls == 'LoudnessNRT':
                replace_loudness(pkg, i, times, energy, main_n / 48000)
            elif cls == 'CurveFloat':
                warp_curve(pkg, i, warp)
            elif cls == 'ScoreAsset':
                write_chart(pkg, i, charts[path.rsplit('_', 1)[1]], t, info, '/FlatScreen/' in path)
            elif cls in ('SoundCue', 'TrackAsset', 'MaestroMapAsset'):
                props, tail = export_props(pkg, i)
                if cls == 'SoundCue':
                    set_float(props, 'Duration', main_n / 48000)
                elif cls == 'TrackAsset':
                    edit_texts(props, song, {'Name': 'title', 'Composer': 'composer', 'ComposerDescription': 'composer_description',
                                             'Year': 'year', 'Description': 'description'})
                    soft_ref(pkg, props, 'ScoreImage', images.get('cover'))
                    # without a portrait: the game's "unknown composer" silhouette instead of the template's composer
                    soft_ref(pkg, props, 'CardImage', images.get('composer', UNKNOWN_COMPOSER))
                else:
                    edit_texts(props, song, {'Name': 'title'})
                    soft_ref(pkg, props, 'Icon', images.get('cover'))
                    for b in ('bIsReleased', 'bUnlockedByDefault', 'bUnlockedByDefault_Switch'):
                        if get(props, b): get(props, b).extra = 1
                set_export_props(pkg, i, props, tail)
        pkg.save()
        fix_bulk_offsets(pkg)
        out[rename_rel(path) + '.uasset'], out[rename_rel(path) + '.uexp'] = pkg.save()
    for k in paths:  # anything that isn't a package (none in the base game, but keep it if present)
        if not k.endswith(('.uasset', '.uexp')): out[rename_rel(k)] = reader.read(k)

    with zipfile.ZipFile(cache, 'w') as z:
        for k, v in out.items(): z.writestr(k, v)
    (build / 'cache_key.txt').write_text(key)
    return out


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
