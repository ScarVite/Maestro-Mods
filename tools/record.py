"""Play-session recorder: what the game saved about the songs you played, as a report to share.

The game writes no log (shipping build), but its save game keeps, per song and difficulty, the score, the maximum
score, how much of it was evaluated, accuracy, stars and play count. Start this before playing, play, press Enter:
it diffs the save, checks custom songs against the installed charts and writes sessions/<date>/report.md.

  record.bat                        (or: python tools/record.py)
  python tools/record.py --check    (scoring formula against base-game songs)
"""
import argparse, datetime, json, struct, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from maestro_mods import GAME_PAK, PAK_NAME, find_game
from kit import pak, save
from kit.song import _int, _items, _name, export_props
from kit.uasset import Package

# Maestro/Content/GameLogic/Settings/ScoringSettings (StatsSettings): points per gesture and cue, and per beat of a
# dynamic (BeatIndexBegin..BeatIndexEnd inclusive). Fermata has no score.
GESTURE, CUE = 40, 60
DYNAMIC = {'Crescendo': 30, 'Decrescendo': 30, 'Sustain': 20, 'Contain': 20, 'Cut': 60}


def chart_points(pkg):
    """{'max': the game's MaxScore for this chart, 'gestures': n, 'cues': n, 'dynamics': {type: points}}"""
    props, _ = export_props(pkg, 0)
    dyn = {}
    for d in _items(pkg, props, 'ScoreDynamics'):
        kind = _name(pkg, d, 'DynamicsType').split('::')[-1]
        dyn[kind] = dyn.get(kind, 0) + DYNAMIC.get(kind, 0) * (_int(d, 'BeatIndexEnd') - _int(d, 'BeatIndexBegin') + 1)
    g, c = len(_items(pkg, props, 'ScoreBeats')), len(_items(pkg, props, 'ScoreCues'))
    return {'max': GESTURE * g + CUE * c + sum(dyn.values()), 'gestures': g, 'cues': c, 'dynamics': dyn}


def installed_charts(game):
    """{ScoringKey (<song>_<difficulty>): chart_points} of the custom songs in the installed mod pak."""
    path = game / 'WindowsNoEditor/Maestro/Content/Paks/~mods' / PAK_NAME
    if not path.exists(): return {}
    r = pak.PakReader(path)
    out = {}
    for k in r.files:
        name = k.rsplit('/', 1)[-1]
        if k.endswith('.uasset') and name.startswith('Score_') and '/FlatScreen/' not in k and not name.startswith('Score_MC_'):
            out[name[len('Score_'):-len('.uasset')]] = chart_points(Package(r.read(k), r.read(k[:-7] + '.uexp')))
    r.f.close()
    return out


def read_save():
    for _ in range(5):  # the game may be writing it right now
        try: return save.read()[1]
        except Exception: time.sleep(1)
    return save.read()[1]


def rows(before, after, charts):
    """One line per song/difficulty that was played or changed this session."""
    plays0, plays1 = before.get('TrackPlayCount', {}), after.get('TrackPlayCount', {})
    stats0, stats1 = before.get('TrackStats', {}), after.get('TrackStats', {})
    out = []
    for key in sorted(set(plays1) | set(stats1)):
        played = plays1.get(key, 0) - plays0.get(key, 0)
        s0, s1 = stats0.get(key, {}), stats1.get(key, {})
        if not played and s0 == s1: continue
        row = dict(key=key, played=played, plays=plays1.get(key, 0), before=s0, after=s1, notes=[])
        if played and s0 == s1:  # the game kept an earlier run (likely your best), so its numbers aren't this run's
            row['notes'] = ['saved stats unchanged: this run did not replace the saved one (the save seems to keep your '
                            'best run), so the numbers above are from an earlier run']
        elif key in charts:
            ch, gap = charts[key], s1.get('MaxScore', 0) - s1.get('EvaluatedMaxScore', 0)
            row['notes'] = ([f'{gap} points never evaluated by the game' + (' (= the cut-off)' if gap == 120 else '')] if gap else []) + \
                           ([] if s1.get('MaxScore') in (None, ch['max']) else
                            [f"saved MaxScore {s1['MaxScore']} != installed chart {ch['max']}: played an older build"])
        if key in charts: row['chart'] = charts[key]
        out.append(row)
    return out


def report(rows_, notes, started):
    fmt = lambda s: (f"{s.get('Score', 0)} / {s.get('EvaluatedMaxScore', 0)} / {s.get('MaxScore', 0)}, "
                     f"{s.get('AverageAccuracy', 0):.1%}, {s.get('NumStars', 0)} stars") if s else '-'
    lines = [f'# Play session {started:%Y-%m-%d %H:%M}', '',
             'Score / evaluated max / max, accuracy, stars, as saved by the game.', '']
    for r in rows_:
        lines.append(f"## {r['key']}{'  (custom)' if 'chart' in r else ''}")
        lines.append(f"- played {r['played']}x this session ({r['plays']} total)")
        lines.append(f"- before: {fmt(r['before'])}")
        lines.append(f"- after: {fmt(r['after'])}")
        if 'chart' in r:
            c = r['chart']
            lines.append(f"- installed chart: {c['gestures']} gestures, {c['cues']} cues, dynamics {c['dynamics']}, max {c['max']}")
        lines += [f'- **{n}**' for n in r['notes']]
        lines.append('')
    if not rows_: lines += ['Nothing changed in the save (no song finished?).', '']
    if notes: lines += ['## Your notes', ''] + notes + ['']
    return '\n'.join(lines)


def check():
    """The scoring formula reproduces the game's MaxScore of base-game charts (values from a real save)."""
    r = pak.PakReader(find_game(None) / GAME_PAK)
    for T, diff, want in [('Verdi_DiesIrae', 'Easy', 10500), ('Orff_CarminaBurana_OFortuna', 'Medium', 8670)]:
        k = f'Maestro/Content/Scores/{T}/Score_{T}_{diff}'
        got = chart_points(Package(r.read(k + '.uasset'), r.read(k + '.uexp')))['max']
        assert got == want, (T, diff, got, want)
    print('scoring formula OK')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help='test the scoring formula on base-game songs')
    ap.add_argument('--game', help='Maestro install folder (default: found via Steam)')
    a = ap.parse_args()
    if a.check: return check()
    if not save.SAVE.exists(): sys.exit(f'No save game at {save.SAVE}: start Maestro once first.')
    started = datetime.datetime.now()
    before = read_save()
    input('Snapshot taken. Play Maestro now (finish the songs, the game saves at the end of each),\n'
          'then come back here and press Enter... ')
    after = read_save()
    print('Anything that felt off (timing, a cue pointing at the wrong section, too hard...)? '
          'One note per line, empty line to finish:')
    notes = []
    while (line := input('> ').strip()): notes.append(f'- {line}')
    out = ROOT / 'sessions' / f'{started:%Y-%m-%d_%H%M}'
    out.mkdir(parents=True, exist_ok=True)
    rows_ = rows(before, after, installed_charts(find_game(a.game)))
    (out / 'report.md').write_text(report(rows_, notes, started), encoding='utf-8')
    (out / 'save_before.json').write_text(json.dumps(before, indent=1))
    (out / 'save_after.json').write_text(json.dumps(after, indent=1))
    print(report(rows_, notes, started))
    print(f'Report: {out / "report.md"}  (share the sessions folder: it holds no audio or game files)')


if __name__ == '__main__':
    main()
