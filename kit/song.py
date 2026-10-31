"""Builds one custom song: clone a base-game song (the template), then swap in the audio, a chart generated from
the music, musician animations warped onto the new beats, and the song's texts."""
import hashlib, json, os, re, statistics, unicodedata, zipfile
from collections import Counter
from pathlib import Path

from . import assets, audio, chart, detect, template, texture
from .uasset import export_props, get, set_export_props

COUNT_IN = chart.COUNT_IN
AUDIO_EXT = {'.flac', '.mp3', '.ogg', '.wav', '.m4a', '.opus', '.aac', '.wma', '.aif', '.aiff'}
IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.webp')
TAIL = 3.0  # s of silence after the music: room for the applause when a file ends abruptly
IMAGES = {'cover': ('cover', 512, 512), 'composer': ('composer_image', 256, 307)}  # kind: (json key, size like the game's)
KIT_HASH = hashlib.sha1(b''.join(p.read_bytes() for p in sorted(Path(__file__).parent.glob('*.py'))  # + learned weights
                                  + sorted(Path(__file__).parent.glob('*.json')))).hexdigest()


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


# ---------------- sections (who plays when) ----------------

def parse_sections(value, duration, name='choir'):
    """Sections: "1:03-1:22, 2:00-2:30" or [[63, 82], [120, 150]] (seconds) -> sorted, non-overlapping [(start, end)]."""
    if not value: return []
    if isinstance(value, str):
        sec = lambda x: sum(float(p) * 60 ** k for k, p in enumerate(reversed(x.strip().split(':'))))
        try:
            value = [[sec(x) for x in part.split('-')] for part in value.split(',') if part.strip()]
        except ValueError:
            raise SystemExit(f'"{name}": write sections like "1:03-1:22, 2:00-2:30", got "{value}"')
    out = []
    for s, e in sorted((float(a), float(b)) for a, b in value):
        if not 0 <= s < e <= duration + 1: raise SystemExit(f'"{name}": section {s:.0f}-{e:.0f} s is outside the song')
        if out and s < out[-1][1] + 1: out[-1] = (out[-1][0], max(e, out[-1][1]))  # merge touching sections
        else: out.append((s, e))
    return out


def manual_sections(song):
    """{family: [(start, end)]} marked by hand (json "sections", and "choir"). They replace the detection for that
    family, and each section start gets a cue on every difficulty."""
    out = {f: parse_sections(v, song['duration'], f) for f, v in (song.get('sections') or {}).items()}
    if 'choir' in song: out['choir'] = parse_sections(song['choir'], song['duration'], 'choir')
    unknown = sorted(set(out) - set(chart.FAMILIES))
    if unknown: raise SystemExit(f'"sections": unknown {", ".join(unknown)}; known: {", ".join(chart.FAMILIES)}')
    return out


def editor_sections(det):
    """Detected sections per family; without the section model relative thresholds (choir: see detect.sections)."""
    if det.get('activity'): return {f: detect.sections(det, f) for f in det['families']}
    out = {}
    for f, s in det['families'].items():
        top = detect.p95(s)
        if f == 'choir': out[f] = detect.sections(det, f)
        elif top >= 0.02: out[f] = detect.sections(det, f, on=max(0.02, 0.4 * top), off=max(0.01, 0.2 * top))
    return out


def detect_sections(song, cache):
    """Instrument detection (cached in `cache`; optional, a failure only loses it) merged with the hand-marked sections.
    Returns (det, the detection as detected (for the editor), hand-marked sections, detected sections, choir sections,
    {family: sections its musicians play in})."""
    det = None
    if detect.available():
        if not detect.cached(cache):
            print(f'[{song["id"]}] detecting instruments (once per song: seconds on a GPU, minutes on a CPU)')
        try:
            det = detect.detect(song['audio'], cache)
        except Exception as ex:  # optional: the build goes on with frequency-band cues
            print(f'! [{song["id"]}] instrument detection failed ({type(ex).__name__}: {ex}), building without it')
    # Hand-marked sections win over the detection (an empty "choir" switches the choir off).
    manual = manual_sections(song)
    auto = editor_sections(det) if det else {}
    raw = {f: list(v) for f, v in det['families'].items()} if det else {}
    for f, secs in manual.items():
        if det:
            det['families'][f] = [float(any(a <= det['start'] + i * det['hop'] <= b for a, b in secs))
                                  for i in range(len(next(iter(raw.values()))))]
    choir = manual['choir'] if 'choir' in manual else auto.get('choir', [])
    # musicians play where their family does: hand-marked, or detected by a section model reliable for that family
    playing = {**{f: s for f, s in auto.items() if detect.reliable(det, f)}, **manual} if det else {}
    return det, raw, manual, auto, choir, playing


def gate_keys(spans, pad, on, off):
    """Curve keys: `on` inside the spans (song seconds), `off` outside, with ramps like the base game's (0.2-0.4 s)."""
    return [(0.0, off)] + [k for s, e in spans for k in
                           ((max(0.0, s + pad - 0.4), off), (s + pad, on), (e + pad, on), (e + pad + 0.2, off))]


def musician_spans(musician, playing):
    """[(start, end)] where a template musician should play: the union of its families' sections in `playing`
    (gaps under 1 s closed, so the ramps never overlap); None = no say, keep the template's motion."""
    fams = [f for f in chart.musician_families(musician) if f in playing]
    if not fams: return None
    out = []
    for s, e in sorted(x for f in fams for x in playing[f]):
        if out and s - out[-1][1] < 1.0: out[-1] = (out[-1][0], max(out[-1][1], e))
        else: out.append((s, e))
    return out


# ---------------- timeline ----------------

def neural_beats(song, analysis, cache):
    """Put the neural beat tracker's beats into `analysis` when it's installed (detect.beats) and returns its
    (beats per bar, a downbeat in seconds) for chart.make_charts; (None, None) = the kit's own tracker and meter
    detection. A json `beats_file` or `bpm_hint` keeps the kit's tracker (they are made for it)."""
    if song.get('beats_file') or song.get('bpm_hint') or not detect.beats_available(): return None, None
    try:
        beats, downs = detect.beats(song['audio'], cache)
    except Exception as ex:  # optional: the kit's own tracker takes over
        print(f'! {song["audio"].name}: neural beat tracking failed ({type(ex).__name__}: {ex}), using the kit\'s tracker')
        return None, None
    if len(beats) < 16: return None, None
    analysis['beats'] = beats
    per_bar = Counter(sum(a <= b < c for b in beats) for a, c in zip(downs, downs[1:]))
    meter = max(per_bar, key=per_bar.get) if per_bar else None
    if meter not in (3, 4): return None, None
    # the bar phase most downbeats agree on (single ones can be off by a beat), anchored mid-song: the first ones may
    # be in a quiet intro that plan_timeline cuts, and a trimmed anchor would snap to beat 0
    idx = [min(range(len(beats)), key=lambda j: abs(beats[j] - d)) for d in downs]
    phase = Counter(j % meter for j in idx).most_common(1)[0][0]
    agree = [j for j in idx if j % meter == phase]
    return meter, beats[agree[len(agree) // 2]]


def plan_timeline(song, analysis, build):
    """Beat times (original audio time), grid resolution, count-in spacing and the silence to prepend."""
    (build / 'beats_detected.txt').write_text(''.join(f'{b:.3f}\n' for b in analysis['beats']))
    beats = list(analysis['beats'])
    if song.get('beats_file'):
        beats = sorted(float(x) for x in (song['base'] / song['beats_file']).read_text().split())
    if len(beats) < 16: raise SystemExit(f'{song["audio"].name}: only {len(beats)} beats found')
    period = statistics.median(b - a for a, b in zip(beats, beats[1:]))
    if not song.get('beats_file'):  # beat 0 = first audible beat, so the opening gesture starts the music
        total = [sum(e) for e in zip(*analysis['bands'])]
        floor = max(total) * 10 ** -3.5  # -35 dB
        start = next(f for f, e in enumerate(total) if e > floor) / analysis['fps']
        beats = [b for b in beats if b >= start - 0.3 * period]
        while beats[0] - period >= start - 0.3 * period:
            beats.insert(0, beats[0] - period)
    g = 2 if period >= 0.45 else 1  # half-beat grid up to 133 BPM so Expert can subdivide busy bars (base: >= 0.28 s apart)
    count_in = period if period >= 0.45 else 2 * period  # base-game count-ins are 0.5-0.8 s apart
    return dict(beats=list(beats), period=period, g=g, count_in=count_in, pad=max(0.0, COUNT_IN * count_in - beats[0]))


def finish_timeline(t, times, energy):
    """Beats up to where the sound is gone (-40 dB; chart.find_ending picks the cut-off inside), applause there,
    and the game grid = count-in + beats (+ half beats) + tail. `cut` is the last beat with sound."""
    total = [l + r for l, r in zip(*energy)]
    peak = max(total)
    end = max((times[i] for i, e in enumerate(total) if e > peak * 1e-4), default=times[-1]) - t['pad']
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
    t.update(beats=beats, cut=cut, grid=grid, applause=end + t['pad'] + 0.3)


# ---------------- build ----------------

def cache_key(reader, song):
    a = song['audio'].stat()
    beats = song['base'] / song['beats_file'] if song.get('beats_file') else None
    images = [(str(p), p.stat().st_mtime_ns) for p in map(lambda k: image_source(song, k), IMAGES) if p and p != song['audio']]
    parts = [KIT_HASH, detect.available(), detect.beats_available(), {k: str(v) for k, v in song.items()}, a.st_size, a.st_mtime_ns, images,
             beats.read_text() if beats and beats.exists() else '', os.fstat(reader.f.fileno()).st_size]
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def loudness_gain(info, song, build):
    """dB that bring the song to the template's loudness (EBU R128) without clipping."""
    (build / 'template.ogg').write_bytes(template.wave_ogg(*info['main_wave']))
    target, _ = audio.loudness_stats(build / 'template.ogg')
    have, peak = audio.loudness_stats(song['audio'])
    if target is None or have is None: return 0.0
    return max(-20.0, min(20.0, target - have, -1.0 - peak if peak is not None else 20.0))


def write_beat_check(song, build, beats, downbeats):
    """build/beat_check.ogg: the song with a click on every beat (higher on bar starts), to check the beats by ear."""
    audio.click_track(beats, downbeats, song['duration'], build / 'clicks.wav')
    audio.run(['-i', str(song['audio']), '-i', str(build / 'clicks.wav'), '-filter_complex',
               '[0:a]aformat=channel_layouts=mono,aresample=%d[m];[m][1:a]amix=inputs=2:duration=first:normalize=0' % audio.RATE,
               '-c:a', 'libvorbis', '-q:a', '3', str(build / 'beat_check.ogg')])
    (build / 'clicks.wav').unlink()


def make_textures(song, reader, build):
    """Custom cover / composer portrait as uncompressed textures: ({pak path: bytes}, {kind: soft object path})."""
    sid, out, images = song['id'], {}, {}
    base_tex = reader.read(texture.TEMPLATE + '.uasset'), reader.read(texture.TEMPLATE + '.uexp')
    for kind, (_, w, h) in IMAGES.items():
        src = image_source(song, kind)
        pixels = audio.image_bgra(src, w, h) if src else None
        if not pixels: continue
        tex = f'/Game/Mods/{sid}/T_{sid}_{kind.title()}'
        out[f'Maestro/Content/{tex[6:]}.uasset'], out[f'Maestro/Content/{tex[6:]}.uexp'] = texture.make_texture(*base_tex, tex, pixels, w, h)
        images[kind] = f'{tex}.{tex.rsplit("/", 1)[1]}'
        audio.save_png(pixels, w, h, build / f'{kind}.png')
        print(f'[{sid}] {kind}: {"album art embedded in the audio file" if src == song["audio"] else src.name}')
    return out, images


def build_song(reader, song, build):
    """Returns {pak path: bytes} for one song. Results are cached in build/ until the song or the kit changes."""
    build.mkdir(parents=True, exist_ok=True)
    sid = song['id']
    key, cache = cache_key(reader, song), build / 'assets.zip'
    if cache.exists() and (build / 'cache_key.txt').exists() and (build / 'cache_key.txt').read_text() == key:
        print(f'[{sid}] unchanged, using cached build')
        with zipfile.ZipFile(cache) as z:
            return {n: z.read(n) for n in z.namelist()}

    st = song['audio'].stat()
    stamp = f'{st.st_size}_{st.st_mtime_ns}'
    for old in [*build.glob('instruments_*.json'), *build.glob('instruments_*.npy'), *build.glob('beats_*.json')]:
        if stamp not in old.name: old.unlink()  # caches of an earlier version of the audio file
    det, raw, manual, auto, choir, playing = detect_sections(song, build / f'instruments_{stamp}.json')
    T = song.get('template') or template.choose_template(det, bool(choir))
    if det:
        heard = sorted(((p, f) for f, p in detect.heard(det).items()), reverse=True)
        print(f'[{sid}] heard: ' + ', '.join(f'{f} {p:.0%}' for p, f in heard if p >= 0.05) + f' -> template {T}'
              + (f"; choir at {', '.join(f'{s // 60:.0f}:{s % 60:02.0f}-{e // 60:.0f}:{e % 60:02.0f}' for s, e in choir)}" if choir else ''))

    paths, pkgs = template.load_template(reader, T)
    info = template.template_info(pkgs)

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
    meter, downbeat = neural_beats(song, analysis, build / f'beats_{stamp}.json')
    t = plan_timeline(song, analysis, build)

    gain = loudness_gain(info, song, build)
    print(f'[{sid}] encoding audio ({gain:+.1f} dB to match "{T}")')
    main, main_n = audio.encode_ogg(song['audio'], build / 'main.ogg', t['pad'], gain_db=gain, tail_s=TAIL)
    fail, fail_n = audio.encode_ogg(song['audio'], build / 'fail.ogg', t['pad'], gain_db=gain, extra_filter='vibrato=f=4:d=0.6',
                                    tail_s=TAIL)
    pstart = song.get('preview_start')
    pstart = max(0.0, min(float(song['duration'] / 3 if pstart is None else pstart), song['duration'] - 12))
    prev, prev_n = audio.encode_ogg(song['audio'], build / 'preview.ogg', start=pstart, length=12, mono=True, gain_db=gain,
                                    extra_filter='afade=t=in:d=0.5,afade=t=out:st=10.5:d=1.5')
    times, energy, _ = audio.loudness(build / 'main.ogg')
    finish_timeline(t, times, energy)

    m = chart.Music(analysis, t['beats'])
    final, t['cut'] = chart.find_ending(m, t['cut'])
    # the concert ends at the applause: the cut-off (validated until 0.3 s after its end) needs time to be scored,
    # base songs leave 0.8-3.3 s; with 0.4 s the game never scored it (EvaluatedMaxScore 120 short in the save)
    t['applause'] = min(max(t['applause'], t['beats'][t['cut'] + 1] + t['pad'] + 1.0), times[-1])
    starts = [(s, f) for f, secs in manual.items() for s, _ in secs]  # hand-marked: exact
    if 'choir' not in manual: starts += [(detect.entrance(det, 'choir', s), 'choir') for s, _ in choir]  # detected: snap
    entries = [(next((j for j, b in enumerate(m.beats) if b >= s - 0.25 * t['period']), final), f) for s, f in sorted(starts)]
    charts, meta = chart.make_charts(m, t['g'], final, t['cut'], info, song.get('meter') or meter,
                                     song['downbeat'] if 'downbeat' in song else downbeat, entries, det)
    sec = lambda gi: round(t['grid'][gi] - t['pad'], 2)  # grid index -> time in the song
    (build / 'editor.json').write_text(json.dumps(dict(
        duration=song['duration'], template=T, bpm=round(60 / t['period'], 1), meter=meta['meter'],
        beats=[round(b, 3) for b in t['beats'][:t['cut'] + 1]],
        downbeats=[round(t['beats'][j], 3) for j in sorted(meta['downbeats']) if j <= t['cut']],
        loud=[round(x, 1) for x in m.loud[:t['cut'] + 1]],
        detection=det and dict(start=det['start'], hop=det['hop'], families=raw, activity=bool(det.get('activity'))),
        auto={f: [list(x) for x in v] for f, v in auto.items()}, manual={f: [list(x) for x in v] for f, v in manual.items()},
        cues={d: [[sec(i), chart.FAMILY_OF.get(n, 'other'), n] for i, n in ch['cues']] for d, ch in charts.items()})))
    print(f'[{sid}] {60 / t["period"]:.0f} BPM, {meta["meter"]}/4, final chord at {m.beats[final]:.1f} s, '
          f'cut-off at {m.beats[t["cut"]]:.1f} s' + (f', choir: {len(choir)} sections' if choir else ''))
    if choir and not info['choir_cue']: print(f'! [{sid}] template "{T}" has no choir; "choir" only works with a choir template')
    for diff, ch in charts.items():
        print(f'    {diff:<7} {chart.summary(ch)}')
    write_beat_check(song, build, t['beats'][:t['cut'] + 1], meta['downbeats'])
    warp = assets.make_warp(info['grid'], info['cut'], t['grid'], COUNT_IN + t['cut'] * t['g'])

    out, images = make_textures(song, reader, build)
    for path, pkg in pkgs.items():
        pkg.names = [rename(n) for n in pkg.names]
        new_pkg = rename('/Game/' + path[len('Maestro/Content/'):])
        pkg.s['guid'] = hashlib.md5(new_pkg.encode()).digest()
        for i in range(len(pkg.exports)):
            cls = pkg.export_class(i)
            if cls == 'SoundWave':
                if '/PREVIEW_' in new_pkg: assets.replace_sound(pkg, i, prev, prev_n, 1)
                elif '/FailMode' in new_pkg: assets.replace_sound(pkg, i, fail, fail_n, 2)
                else: assets.replace_sound(pkg, i, main, main_n, 2)
            elif cls == 'LoudnessNRT':
                assets.replace_loudness(pkg, i, times, energy, main_n / 48000)
            elif cls == 'CurveFloat':
                assets.warp_curve(pkg, i, warp)
                name = new_pkg.rsplit('/', 1)[1]
                if '/Musicians/Choir' in new_pkg and name.endswith(('_Idle', '_NotesFrequency')):
                    # The choir sings only in the song's choir sections (Idle 0 = singing), never at the template's.
                    on, off = (0.0, 1.0) if name.endswith('_Idle') else (0.35, 0.0)
                    assets.set_curve(pkg, i, gate_keys(choir, t['pad'], on, off))
                elif '/Musicians/' in new_pkg and name.endswith('_Idle'):
                    spans = musician_spans(name[:-len('_Idle')], playing)
                    if spans is not None: assets.set_curve(pkg, i, gate_keys(spans, t['pad'], 0.0, 1.0))
            elif cls == 'ScoreAsset' and path.rsplit('_', 1)[1] in charts:  # (Verdi also has an unused Masterclass chart)
                assets.write_chart(pkg, i, charts[path.rsplit('_', 1)[1]], t, info, '/FlatScreen/' in path)
            elif cls in ('SoundCue', 'TrackAsset', 'MaestroMapAsset'):
                props, tail = export_props(pkg, i)
                if cls == 'SoundCue':
                    assets.set_float(props, 'Duration', main_n / 48000)
                elif cls == 'TrackAsset':
                    assets.edit_texts(props, song, {'Name': 'title', 'Composer': 'composer', 'ComposerDescription': 'composer_description',
                                                    'Year': 'year', 'Description': 'description'})
                    assets.soft_ref(pkg, props, 'ScoreImage', images.get('cover'))
                    # without a portrait: the game's "unknown composer" silhouette instead of the template's composer
                    assets.soft_ref(pkg, props, 'CardImage', images.get('composer', assets.UNKNOWN_COMPOSER))
                else:
                    assets.edit_texts(props, song, {'Name': 'title'})
                    assets.soft_ref(pkg, props, 'Icon', images.get('cover'))
                    for b in ('bIsReleased', 'bUnlockedByDefault', 'bUnlockedByDefault_Switch'):
                        if get(props, b): get(props, b).extra = 1
                set_export_props(pkg, i, props, tail)
        pkg.save()
        assets.fix_bulk_offsets(pkg)
        out[rename_rel(path) + '.uasset'], out[rename_rel(path) + '.uexp'] = pkg.save()
    for k in paths:  # anything that isn't a package (none in the base game, but keep it if present)
        if not k.endswith(('.uasset', '.uexp')): out[rename_rel(k)] = reader.read(k)

    with zipfile.ZipFile(cache, 'w') as z:
        for k, v in out.items(): z.writestr(k, v)
    (build / 'cache_key.txt').write_text(key)
    return out
