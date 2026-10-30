"""Score the chart generator against the game's own hand-made charts (needs Maestro installed).

Runs the generator on base-game songs and compares with the official charts: beat placement, start, end,
gesture timing, and the combination rules of the base game (no two-hand gestures or cues during dynamics).

  python tools/evaluate.py [Song_Name ...]
"""
import bisect, statistics, struct, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maestro_mods import GAME_PAK, find_game
from kit import audio, chart, pak, song as songlib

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


def conflicts(ch):
    spans = [(b, e) for t, b, e in ch['dynamics'] if t != 'Cut']
    inside = lambda i: any(b <= i <= e for b, e in spans)
    return sum(1 for i, s, _ in ch['tokens'] if len(s) == 2 and inside(i)) + sum(1 for i, _ in ch['cues'] if inside(i))


def evaluate(reader, T, tmp):
    _, pkgs = songlib.load_template(reader, T)
    info = songlib.template_info(pkgs)
    ogg = tmp / f'{T}.ogg'
    ogg.write_bytes(songlib.wave_ogg(*info['main_wave']))
    analysis = audio.analyse(ogg)
    t = songlib.plan_timeline({'audio': ogg, 'base': tmp}, analysis, tmp)
    times, energy, _ = audio.loudness(ogg)
    songlib.finish_timeline(t, [x + t['pad'] for x in times], energy)
    m = chart.Music(analysis, t['beats'])
    final, t['cut'] = chart.find_ending(m, t['cut'])
    charts, meta = chart.make_charts(m, t['g'], final, t['cut'], info)
    sec = lambda gi: t['grid'][gi] - t['pad']  # our grid index -> time in the song's own audio

    ref_grid, ref_expert, ref_cut = official(pkgs, T, 'Expert')
    music = t['beats'][:t['cut'] + 1]
    row = dict(song=T, beats_on_grid=statistics.mean(near(b, ref_grid, 0.07) for b in music))
    for d in DIFFS:
        _, ref, ref_cut = official(pkgs, T, d)
        ours = sorted(sec(i) for i, _, _ in charts[d]['tokens'])
        row[d] = dict(on_expert=statistics.mean(near(x, ref_expert, 0.08) for x in ours),
                      start=ours[0] - ref[0], end=ours[-1] - ref[-1], cut=sec(songlib.COUNT_IN + t['cut'] * t['g']) - ref_cut,
                      conflicts=conflicts(charts[d]))
    return row


def main():
    reader = pak.PakReader(find_game(None) / GAME_PAK)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for T in sys.argv[1:] or SONGS:
            r = evaluate(reader, T, Path(tmp))
            rows.append(r)
            print(f"{T:34} beats on grid {r['beats_on_grid']:4.0%} | " + ' | '.join(
                f"{d[0]}: on-gesture {r[d]['on_expert']:4.0%} start {r[d]['start']:+5.1f}s end {r[d]['end']:+5.1f}s "
                f"cut {r[d]['cut']:+5.1f}s conflicts {r[d]['conflicts']}" for d in ('Easy', 'Expert')), flush=True)
    print('MEAN beats on grid {:.0%}, Expert gestures on official gestures {:.0%}, |start| {:.1f}s, |end| {:.1f}s, conflicts {}'.format(
        statistics.mean(r['beats_on_grid'] for r in rows), statistics.mean(r['Expert']['on_expert'] for r in rows),
        statistics.mean(abs(r[d]['start']) for r in rows for d in DIFFS), statistics.mean(abs(r[d]['end']) for r in rows for d in DIFFS),
        sum(r[d]['conflicts'] for r in rows for d in DIFFS)))


if __name__ == '__main__':
    main()
