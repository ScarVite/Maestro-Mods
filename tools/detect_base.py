"""Run the instrument detection on every base-game song (cached in build/eval/), as data for tools/evaluate.py and
tools/train_cues.py. Needs the setup.bat environment.

  .venv\\Scripts\\python tools/detect_base.py
"""
import re, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from maestro_mods import GAME_PAK, find_game
from kit import detect, pak, song as songlib

EVAL_HOP = 2.0  # training data: every 2 s is plenty (10 s windows overlap), half the time of the 1 s used for songs


def base_songs(reader):
    return sorted(m.group(1) for k in reader.files
                  for m in [re.fullmatch(r'Maestro/Content/Scores/([^/]+)/DA_Track_\1\.uasset', k)] if m)


def main():
    reader = pak.PakReader(find_game(None) / GAME_PAK)
    (ROOT / 'build' / 'eval').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for T in base_songs(reader):
            cache = ROOT / 'build' / 'eval' / f'{T}.json'
            if cache.with_suffix('.npy').exists(): continue
            t0 = time.time()
            _, pkgs = songlib.load_template(reader, T)
            ogg = Path(tmp) / f'{T}.ogg'
            ogg.write_bytes(songlib.wave_ogg(*songlib.template_info(pkgs)['main_wave']))
            detect.analyse(ogg, cache, hop=EVAL_HOP)
            print(f'{T}: {time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()
