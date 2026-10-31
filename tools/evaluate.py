"""Score the chart generator against the game's own hand-made charts (needs Maestro installed).

Runs the generator on base-game songs and compares with the official charts: beat placement, start, end,
gesture timing, the combination rules of the base game (no two-hand gestures or cues during dynamics), whether cues
point at the same instrument family as the official ones, and choir sections vs the official choir animation.

  python tools/evaluate.py [--no-detect] [--unseen] [Song_Name ...]

--unseen: the learned cue model (kit/cue_model.json) is retrained without the song being scored, so the cue
numbers show how it does on music it has never seen (as for your own songs).

Instrument detection (setup.bat) is used when installed; results are cached in build/eval/.
"""
import bisect, statistics, struct, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maestro_mods import GAME_PAK, find_game
from kit import audio, chart, cue_model, detect, pak, song as songlib
from kit.uasset import read_props
from detect_base import EVAL_HOP
import train_sections

SONGS = ['Vivaldi_Winter', 'Dvorak_FromTheNewWorld', 'Tchaikovski_SwanLake', 'SaintSaens_DanseMacabre',
         'Mozart_FigaroWedding', 'Verdi_DiesIrae', 'Prokofiev_BattleIce', 'Wagner_RideOfTheValkyries']
DIFFS = ('Easy', 'Medium', 'Hard', 'Expert')


def near(t, ref, tol):
    i = bisect.bisect_left(ref, t)
    return any(abs(t - ref[j]) <= tol for j in (i - 1, i) if 0 <= j < len(ref))


def official(pkgs, T, diff):
    pkg = pkgs[f'Maestro/Content/Scores/{T}/Score_{T}_{diff}']
    props, _ = songlib.export_props(pkg, 0)
    v = songlib.get(props, 'Beats').value
    grid = struct.unpack_from('<%df' % struct.unpack_from('<i', v)[0], v, 4)
    toks = sorted(grid[songlib._int(i, 'BeatIndex')] for i in songlib._items(pkg, props, 'ScoreBeats'))
    cuts = [grid[songlib._int(d, 'BeatIndexBegin')] for d in songlib._items(pkg, props, 'ScoreDynamics')
            if songlib._name(pkg, d, 'DynamicsType').endswith('::Cut')]
    return grid, toks, max(cuts) if cuts else toks[-1]


def official_cues(pkgs, T):
    """[(time, family)] of the official Expert cues."""
    pkg = pkgs[f'Maestro/Content/Scores/{T}/Score_{T}_Expert']
    props, _ = songlib.export_props(pkg, 0)
    v = songlib.get(props, 'Beats').value
    grid = struct.unpack_from('<%df' % struct.unpack_from('<i', v)[0], v, 4)
    return [(grid[songlib._int(c, 'BeatIndex')], chart.FAMILY_OF.get(songlib._name(pkg, c, 'Instrument'), 'other'))
            for c in songlib._items(pkg, props, 'ScoreCues')]


def official_choir(pkgs):
    """[(start, end)] where the official choir animation sings (Idle curve at 0), all choir groups together."""
    out = []
    for path, pkg in pkgs.items():
        if '/Musicians/Choir' not in path or not path.endswith('_Idle'): continue
        props, _ = songlib.export_props(pkg, 0)
        v = songlib.get(read_props(pkg, songlib.get(props, 'FloatCurve').value)[0], 'Keys').value
        keys = [struct.unpack_from('<ff', v, 53 + 27 * k + 3) for k in range(struct.unpack_from('<i', v)[0])]
        out += [(a[0], b[0]) for a, b in zip(keys, keys[1:]) if a[1] < 0.5 and b[1] < 0.5]
    return out


def overlap(a, b, length):
    """Intersection over union of two sets of [(start, end)], sampled every 0.5 s."""
    inside = lambda spans, t: any(s <= t <= e for s, e in spans)
    ts = [k / 2 for k in range(int(length * 2))]
    both = sum(inside(a, t) and inside(b, t) for t in ts)
    either = sum(inside(a, t) or inside(b, t) for t in ts)
    return both / either if either else 1.0


def conflicts(ch):
    spans = [(b, e) for t, b, e in ch['dynamics'] if t != 'Cut']
    inside = lambda i: any(b <= i <= e for b, e in spans)
    return sum(1 for i, s, _ in ch['tokens'] if len(s) == 2 and inside(i)) + sum(1 for i, _ in ch['cues'] if inside(i))


def evaluate(reader, T, tmp, use_detect=True):
    _, pkgs = songlib.load_template(reader, T)
    info = songlib.template_info(pkgs)
    ogg = tmp / f'{T}.ogg'
    ogg.write_bytes(songlib.wave_ogg(*info['main_wave']))
    det = None
    if use_detect and detect.available():
        cache = Path(__file__).resolve().parents[1] / 'build' / 'eval' / f'{T}.json'
        cache.parent.mkdir(parents=True, exist_ok=True)
        det = train_sections.unseen(T, detect.detect(ogg, cache, hop=EVAL_HOP))
    analysis = audio.analyse(ogg)
    meter, downbeat = songlib.neural_beats({'audio': ogg}, analysis, Path(__file__).resolve().parents[1] / 'build' / 'eval' / f'{T}.beats.json')
    t = songlib.plan_timeline({'audio': ogg, 'base': tmp}, analysis, tmp)
    times, energy, _ = audio.loudness(ogg)
    songlib.finish_timeline(t, [x + t['pad'] for x in times], energy)
    m = chart.Music(analysis, t['beats'])
    final, t['cut'] = chart.find_ending(m, t['cut'])
    choir = detect.sections(det, 'choir') if det else []
    entries = [next((j for j, b in enumerate(m.beats) if b >= detect.entrance(det, 'choir', s) - 0.25 * t['period']), final)
               for s, _ in choir]
    charts, meta = chart.make_charts(m, t['g'], final, t['cut'], info, meter, downbeat, entries=[(j, 'choir') for j in entries], det=det)
    sec = lambda gi: t['grid'][gi] - t['pad']  # our grid index -> time in the song's own audio

    ref_cues = official_cues(pkgs, T)
    ours_cues = [(sec(i), chart.FAMILY_OF.get(n, 'other')) for i, n in charts['Expert']['cues']]
    same = lambda c, pool: any(f == c[1] and abs(t - c[0]) <= 2.0 for t, f in pool)
    truth_choir = official_choir(pkgs)

    ref_grid, ref_expert, ref_cut = official(pkgs, T, 'Expert')
    music = t['beats'][:t['cut'] + 1]
    row = dict(song=T, beats_on_grid=statistics.mean(near(b, ref_grid, 0.07) for b in music),
               cue_recall=statistics.mean(same(c, ours_cues) for c in ref_cues) if ref_cues else None,
               cue_precision=statistics.mean(same(c, ref_cues) for c in ours_cues) if ours_cues else None,
               choir=overlap(truth_choir, choir, ref_cut) if truth_choir else None)
    for d in DIFFS:
        _, ref, ref_cut = official(pkgs, T, d)
        ours = sorted(sec(i) for i, _, _ in charts[d]['tokens'])
        row[d] = dict(on_expert=statistics.mean(near(x, ref_expert, 0.08) for x in ours),
                      start=ours[0] - ref[0], end=ours[-1] - ref[-1], cut=sec(songlib.COUNT_IN + t['cut'] * t['g']) - ref_cut,
                      conflicts=conflicts(charts[d]))
    return row


def main():
    use_detect = '--no-detect' not in sys.argv
    songs = [a for a in sys.argv[1:] if not a.startswith('--')] or SONGS
    reader = pak.PakReader(find_game(None) / GAME_PAK)
    rows = []
    if '--unseen' in sys.argv:
        import train_cues
        data = train_cues.dataset(reader)
    with tempfile.TemporaryDirectory() as tmp:
        for T in songs:
            if '--unseen' in sys.argv:
                cue_model._weights = list(train_cues.train([r for S, rs in data if S != T for r in rs]))
            r = evaluate(reader, T, Path(tmp), use_detect)
            rows.append(r)
            pct = lambda v: f'{v:4.0%}' if v is not None else '   -'
            print(f"{T:34} cues same family: recall {pct(r['cue_recall'])} precision {pct(r['cue_precision'])}"
                  f" | choir overlap {pct(r['choir'])}", flush=True)
            print(f"{'':34} beats on grid {r['beats_on_grid']:4.0%} | " + ' | '.join(
                f"{d[0]}: on-gesture {r[d]['on_expert']:4.0%} start {r[d]['start']:+5.1f}s end {r[d]['end']:+5.1f}s "
                f"cut {r[d]['cut']:+5.1f}s conflicts {r[d]['conflicts']}" for d in ('Easy', 'Expert')), flush=True)
    print('MEAN beats on grid {:.0%}, Expert gestures on official gestures {:.0%}, |start| {:.1f}s, |end| {:.1f}s, conflicts {}'.format(
        statistics.mean(r['beats_on_grid'] for r in rows), statistics.mean(r['Expert']['on_expert'] for r in rows),
        statistics.mean(abs(r[d]['start']) for r in rows for d in DIFFS), statistics.mean(abs(r[d]['end']) for r in rows for d in DIFFS),
        sum(r[d]['conflicts'] for r in rows for d in DIFFS)))
    vals = lambda k: [r[k] for r in rows if r[k] is not None]
    print('MEAN cues on the same instrument family: recall {:.0%}, precision {:.0%}{}'.format(
        statistics.mean(vals('cue_recall')), statistics.mean(vals('cue_precision')),
        ', choir overlap {:.0%}'.format(statistics.mean(vals('choir'))) if vals('choir') else ''))


if __name__ == '__main__':
    main()
