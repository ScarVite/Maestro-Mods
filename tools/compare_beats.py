"""Beat trackers against the official beat grids of the base-game songs.

For each song: the kit's own tracker (kit/audio.py) and beat_this (neural, CPJKU) on the song's own audio. Scored where
the official Expert chart plays (first gesture .. cut-off): precision = share of tracked beats within 70 ms of an
official grid entry, recall = share of official grid entries within 70 ms of a tracked beat (the grid may hold half
beats too, so recall is lower for both), bars = share of tracked downbeats that sit on official gestures' grid.

  .venv\\Scripts\\python tools/compare_beats.py [Song ...]
"""
import bisect, sys, tempfile, time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
import evaluate
from detect_base import base_songs
from maestro_mods import GAME_PAK, find_game
from kit import audio, pak, template


def near(ts, ref, tol=0.07):
    ref = sorted(ref)
    out = []
    for t in ts:
        i = bisect.bisect_left(ref, t)
        out.append(any(abs(t - ref[j]) <= tol for j in (i - 1, i) if 0 <= j < len(ref)))
    return out


def score(beats, grid, lo, hi):
    b = [x for x in beats if lo <= x <= hi]
    g = [x for x in grid if lo <= x <= hi]
    return np.mean(near(b, grid)) if b else 0.0, np.mean(near(g, b)) if g else 0.0


def main():
    from beat_this.inference import Audio2Beats
    a2b = Audio2Beats('final0', 'cuda' if __import__('torch').cuda.is_available() else 'cpu')
    reader = pak.PakReader(find_game(None) / GAME_PAK)
    songs = [a for a in sys.argv[1:]] or [T for T in base_songs(reader) if not T.startswith('Tutorial')]
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for T in songs:
            _, pkgs = template.load_template(reader, T)
            ogg = Path(tmp) / f'{T}.ogg'
            ogg.write_bytes(template.wave_ogg(*template.template_info(pkgs)['main_wave']))
            grid, toks, cut = evaluate.official(pkgs, T, 'Expert')
            lo, hi = toks[0] - 0.1, cut + 0.1
            t0 = time.time()
            kit = audio.analyse(ogg)['beats']
            t1 = time.time()
            pcm = np.frombuffer(audio.decode(ogg, 1, rate=22050)[0].tobytes(), dtype=np.float32)
            bt, down = a2b(pcm, 22050)
            t2 = time.time()
            r = (T, *score(kit, grid, lo, hi), *score(list(bt), grid, lo, hi), t1 - t0, t2 - t1)
            rows.append(r)
            print(f'{T:42} kit: precision {r[1]:4.0%} recall {r[2]:4.0%} ({r[5]:3.0f} s) | '
                  f'beat_this: precision {r[3]:4.0%} recall {r[4]:4.0%} ({r[6]:3.0f} s)', flush=True)
    m = np.mean([r[1:5] for r in rows], axis=0)
    print(f'MEAN kit: precision {m[0]:.0%} recall {m[1]:.0%} | beat_this: precision {m[2]:.0%} recall {m[3]:.0%}')


if __name__ == '__main__':
    main()
