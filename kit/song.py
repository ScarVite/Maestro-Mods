"""Builds one custom song by cloning a base-game song (the template) and swapping audio, chart and texts."""
import copy, hashlib, json, math, re, statistics, struct
from pathlib import Path

from . import audio
from .uasset import Package, Reader, export_props, fstr, get, read_struct_array, set_export_props, write_struct_array

DEFAULT_TEMPLATE = 'Dvorak_FromTheNewWorld'
TRACK_LIST = 'Maestro/Content/LEVEL/Teatro/DA_Tracks'
COUNT_IN = 8  # every base-game score starts with 8 count-in beats (NumInitialBeatsToSkip)


def load_song(folder):
    folder = Path(folder)
    song = json.loads((folder / 'song.json').read_text(encoding='utf-8'))
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*[A-Za-z]', song.get('id', '')):
        raise SystemExit(f'{folder}: "id" must be letters/digits/underscores, start and end with a letter')
    for k in ('title', 'composer', 'audio'):
        if not song.get(k): raise SystemExit(f'{folder}: song.json needs "{k}"')
    song['audio'] = (folder / song['audio']).resolve()
    if not song['audio'].exists(): raise SystemExit(f'{folder}: audio file not found: {song["audio"]}')
    song['folder'] = folder
    return song


# ---------------- timeline ----------------

def plan_timeline(song, build):
    """Beat times for the game (count-in + music + tail), the audio pad, cut beat and applause time."""
    if song.get('beats_file'):
        beats = [float(x) for x in (song['folder'] / song['beats_file']).read_text().split()]
    else:
        beats, bpm = audio.detect_beats(song['audio'], song.get('bpm_hint'))
        print(f'  detected {len(beats)} beats, ~{bpm:.0f} BPM')
    (build / 'beats_detected.txt').write_text('\n'.join(f'{b:.3f}' for b in beats) + '\n')
    gaps = [beats[i + 1] - beats[i] for i in range(len(beats) - 1)]
    period = statistics.median(gaps)
    count_in = period if period >= 0.45 else 2 * period  # base-game count-ins are 0.5-0.8 s apart
    pad = max(0.0, COUNT_IN * count_in - beats[0])
    music = [b + pad for b in beats]
    return dict(pad=pad, music=music, count_in=count_in, period=period)


def finish_timeline(t, times, energy):
    """Pick the cut beat from where the sound actually ends, and extend beats past it like the base game."""
    total = [l + r for l, r in zip(*energy)]
    peak = max(total)
    end = max((times[i] for i, e in enumerate(total) if e > peak * 1e-4), default=times[-1])  # -40 dB
    music, period = t['music'], statistics.median([t['music'][i + 1] - t['music'][i] for i in range(-9, -1)])
    while music[-1] < end - 0.5 * period:
        music.append(music[-1] + period)
    cut = next(i for i, b in enumerate(music) if b >= end - 0.5 * period)
    music = music[:cut + 1]
    tail = [music[-1] + period * (k + 1) for k in range(16)]
    count_in = [music[0] - t['count_in'] * (COUNT_IN - k) for k in range(COUNT_IN)]
    t.update(beats=count_in + music + tail, cut=COUNT_IN + cut, applause=end + 0.3, sound_end=end)


# ---------------- chart remapping ----------------

def _int(item, name):
    return struct.unpack('<i', get(item, name).value)[0]


def _set_int(item, name, v):
    get(item, name).value = struct.pack('<i', v)


CHART_ARRAYS = {'ScoreBeats': ('BeatIndex',), 'ScoreCues': ('BeatIndex',),
                'ScoreInstruments': ('BeatIndexBegin',), 'ScoreDynamics': ('BeatIndexBegin', 'BeatIndexEnd')}


def remap_chart(pkg, props, t):
    """Tile the template's gesture/cue/dynamics patterns over the new song and move its ending onto the new cut beat."""
    arrays = {k: read_struct_array(pkg, get(props, k).value) for k in CHART_ARRAYS if get(props, k)}
    dyn = arrays.get('ScoreDynamics', (None, []))[1]
    cuts = [_int(d, 'BeatIndexBegin') for d in dyn if pkg.name(*struct.unpack('<ii', get(d, 'DynamicsType').value)).endswith('::Cut')]
    old_cut = max(cuts) if cuts else max(_int(i, 'BeatIndex') for i in arrays['ScoreBeats'][1])
    new_cut, n_beats = t['cut'], len(t['beats'])
    old_end, new_end = old_cut - 8, new_cut - 8  # last two bars belong to the ending
    period = max(4, (old_end - COUNT_IN) // 4 * 4)

    def targets(first, last):
        if first >= old_end: return [new_cut - old_cut]
        if first < COUNT_IN: return [0]
        shifts, k = [], 0
        while last + k * period < new_end:
            shifts.append(k * period); k += 1
        return shifts

    for name, (info, items) in arrays.items():
        fields = CHART_ARRAYS[name]
        out = []
        for it in items:
            idx = [_int(it, f) for f in fields]
            for shift in targets(idx[0], idx[-1]):
                if idx[-1] + shift >= n_beats or idx[0] + shift < 0: continue
                c = copy.deepcopy(it)
                for f, v in zip(fields, idx): _set_int(c, f, v + shift)
                out.append(c)
        out.sort(key=lambda it: _int(it, fields[0]))
        get(props, name).value = write_struct_array(pkg, info, out)

    b = t['beats']
    get(props, 'Beats').value = struct.pack('<i', len(b)) + struct.pack(f'<{len(b)}f', *b)
    get(props, 'ApplauseTime').value = struct.pack('<f', t['applause'])


# ---------------- per-asset edits ----------------

def invariant_text(s):
    """FText with no string-table/localisation history (HistoryType None, culture invariant)."""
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
    duration = samples / 48000
    set_float(props, 'Duration', duration)
    set_float(props, 'TotalSamples', float(samples))
    set_int(props, 'NumChannels', channels)
    set_int(props, 'SampleRate', 48000)
    guid = hashlib.md5(ogg).digest()  # fresh CompressedDataGuid so no cached decode of the template is reused
    new_tail = head + struct.pack('<IiiQ', flags, len(ogg), len(ogg), 0) + ogg + guid
    set_export_props(pkg, i, props, new_tail)
    return duration


def fix_bulk_offsets(pkg):
    """Inline audio payloads store their absolute file offset; patch it after layout is known."""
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
    out = struct.pack('<ifi', 0, duration, flag) + struct.pack('<i', 3)
    intervals = b''
    for key in (-1, 0, 1):
        es = [e * scale for e in channels[key]]
        out += struct.pack('<ii', key, len(es)) + b''.join(struct.pack('<iff', key, t, e) + struct.pack('<f', db(e)) for t, e in zip(times, es))
        intervals += struct.pack('<iff', key, min(map(db, es)), max(map(db, es)))
    out += struct.pack('<i', 3) + intervals
    set_float(props, 'DurationInSeconds', duration)
    set_export_props(pkg, i, props, out)


def edit_texts(props, song, mapping):
    for prop, key in mapping.items():
        p = get(props, prop)
        if p and song.get(key) is not None: p.value = invariant_text(str(song[key]))


# ---------------- build ----------------

def build_song(reader, song, build):
    T, sid = song.get('template', DEFAULT_TEMPLATE), song['id']
    build.mkdir(parents=True, exist_ok=True)
    src_prefix = f'Maestro/Content/Scores/{T}/'
    preview = f'Maestro/Content/Scores/AllTracks_Preview/PREVIEW_{T}.'
    paths = sorted(k for k in reader.files if k.startswith(src_prefix) or k.startswith(preview))
    if not any(k.endswith(f'DA_Track_{T}.uasset') for k in paths):
        raise SystemExit(f'template "{T}" not found in the game files (run "templates" to list them)')

    def rename(s):
        s = s.replace(T, sid)
        s = s.replace(f'/Game/Scores/AllTracks_Preview/PREVIEW_{sid}', f'/Game/Mods/{sid}/PREVIEW_{sid}')
        s = s.replace(f'/Game/Scores/{sid}/', f'/Game/Mods/{sid}/')
        if s.startswith(('Achievements.', 'Leaderboard.')) and sid in s:
            return 'None'  # keep custom songs away from Steam achievements/leaderboards
        return s

    def rename_rel(path):  # 'Maestro/Content/...' pak path <-> '/Game/...' package path
        return 'Maestro/Content/' + rename('/Game/' + path[len('Maestro/Content/'):])[len('/Game/'):]

    print(f'[{sid}] analysing audio')
    t = plan_timeline(song, build)
    print(f'[{sid}] encoding audio (pad {t["pad"]:.2f}s)')
    main, main_n = audio.encode_ogg(song['audio'], build / 'main.ogg', t['pad'])
    fail, fail_n = audio.encode_ogg(song['audio'], build / 'fail.ogg', t['pad'], extra_filter='vibrato=f=4:d=0.6')
    pstart = song.get('preview_start', 60)
    prev, prev_n = audio.encode_ogg(song['audio'], build / 'preview.ogg', start=pstart, length=12, mono=True,
                                    extra_filter='afade=t=in:d=0.5,afade=t=out:st=10.5:d=1.5')
    times, energy, duration = audio.loudness(build / 'main.ogg')
    finish_timeline(t, times, energy)
    audio.click_track([b - t['pad'] for b in t['beats'][COUNT_IN:]], duration, build / 'clicks.wav')
    audio.run(['-i', str(song['audio']), '-i', str(build / 'clicks.wav'), '-filter_complex',
               '[0:a]aformat=channel_layouts=mono,aresample=%d[m];[m][1:a]amix=inputs=2:duration=first:normalize=0' % audio.RATE,
               '-c:a', 'libvorbis', '-q:a', '3', str(build / 'beat_check.ogg')])
    print(f'[{sid}] {len(t["beats"])} beats, music ends {t["sound_end"] - t["pad"]:.1f}s, cut on beat {t["cut"]}')

    out = {}
    for path in paths:
        if not path.endswith('.uasset'):
            if not path.endswith('.uexp'): out[rename_rel(path)] = reader.read(path)
            continue
        base = path[:-7]
        pkg = Package(reader.read(path), reader.read(base + '.uexp'))
        pkg.names = [rename(n) for n in pkg.names]
        new_pkg = rename('/Game/' + base[len('Maestro/Content/'):])
        pkg.s['guid'] = hashlib.md5(new_pkg.encode()).digest()
        for i in range(len(pkg.exports)):
            cls = pkg.export_class(i)
            if cls == 'SoundWave':
                if '/PREVIEW_' in new_pkg: replace_sound(pkg, i, prev, prev_n, 1)
                elif '/FailMode' in new_pkg: replace_sound(pkg, i, fail, fail_n, 2)
                else: replace_sound(pkg, i, main, main_n, 2)
                continue
            if cls == 'LoudnessNRT':
                replace_loudness(pkg, i, times, energy, main_n / 48000); continue
            props, tail = export_props(pkg, i)
            if cls == 'SoundCue':
                set_float(props, 'Duration', main_n / 48000)
            elif cls == 'TrackAsset':
                edit_texts(props, song, {'Name': 'title', 'Composer': 'composer', 'ComposerDescription': 'composer_description',
                                         'Year': 'year', 'Description': 'description'})
            elif cls == 'MaestroMapAsset':
                edit_texts(props, song, {'Name': 'title'})
                for b in ('bIsReleased', 'bUnlockedByDefault', 'bUnlockedByDefault_Switch'):
                    if get(props, b): get(props, b).extra = 1
            elif cls == 'ScoreAsset':
                remap_chart(pkg, props, t)
            else:
                continue
            set_export_props(pkg, i, props, tail)
        pkg.save()
        fix_bulk_offsets(pkg)
        ua, ue = pkg.save()
        out[rename_rel(path)], out[rename_rel(base + '.uexp')] = ua, ue
    return out


def track_list_override(reader, song_ids):
    """The base game's track list with the custom songs appended."""
    pkg = Package(reader.read(TRACK_LIST + '.uasset'), reader.read(TRACK_LIST + '.uexp'))
    props, tail = export_props(pkg, 0)
    p = get(props, 'TrackAssets')
    n = struct.unpack_from('<i', p.value)[0]
    extra = b''
    for sid in song_ids:
        ref = f'/Game/Mods/{sid}/DA_Track_{sid}.DA_Track_{sid}'
        extra += struct.pack('<ii', pkg.name_index(ref), 0) + fstr('')
    p.value = struct.pack('<i', n + len(song_ids)) + p.value[4:] + extra
    set_export_props(pkg, 0, props, tail)
    ua, ue = pkg.save()
    return {TRACK_LIST + '.uasset': ua, TRACK_LIST + '.uexp': ue}
