"""Maestro custom song kit.

  python maestro_mods.py build                 build every song in songs/ and install the mod pak
  python maestro_mods.py build --out DIR       write the pak to DIR instead of the game folder
  python maestro_mods.py templates             list base-game songs usable as "template"

Options: --game PATH (Maestro install folder, auto-detected from Steam otherwise)
"""
import argparse, os, re, sys
from pathlib import Path

from kit import pak, song as songlib
from kit.verify import verify

ROOT = Path(__file__).resolve().parent
PAK_NAME = 'MaestroCustomSongs_P.pak'  # _P = patch priority, loaded on top of the base game
GAME_PAK = 'WindowsNoEditor/Maestro/Content/Paks/pakchunk0-WindowsNoEditor.pak'


def find_game(arg):
    candidates = [Path(arg)] if arg else []
    if not arg:
        candidates.append(ROOT.parent)  # kit placed inside the game folder
        steam = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Steam'
        libs = [steam]
        vdf = steam / 'steamapps' / 'libraryfolders.vdf'
        if vdf.exists():
            libs += [Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s+"(.+?)"', vdf.read_text(errors='ignore'))]
        candidates += [lib / 'steamapps' / 'common' / 'Maestro' for lib in libs]
    for c in candidates:
        if (c / GAME_PAK).exists(): return c
    raise SystemExit('Maestro not found. Pass --game "X:\\...\\steamapps\\common\\Maestro".')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['build', 'templates'])
    ap.add_argument('--game')
    ap.add_argument('--out')
    a = ap.parse_args()
    game = find_game(a.game)
    reader = pak.PakReader(game / GAME_PAK)

    if a.command == 'templates':
        for k in sorted(reader.files):
            m = re.fullmatch(r'Maestro/Content/Scores/([^/]+)/DA_Track_\1\.uasset', k)
            if m: print(m.group(1))
        return

    songs = [songlib.load_song(d) for d in sorted((ROOT / 'songs').iterdir()) if (d / 'song.json').exists()]
    if not songs: raise SystemExit('No songs found in songs/*/song.json')
    ids = [s['id'] for s in songs]
    if len(set(ids)) != len(ids): raise SystemExit('Two songs share the same "id"')
    files = {}
    for s in songs:
        files.update(songlib.build_song(reader, s, s['folder'] / 'build'))
    files.update(songlib.track_list_override(reader, ids))

    out_dir = Path(a.out) if a.out else game / 'WindowsNoEditor/Maestro/Content/Paks/~mods'
    out_dir.mkdir(parents=True, exist_ok=True)
    pak.write_pak(str(out_dir / PAK_NAME), files)
    problems = verify(str(out_dir / PAK_NAME), reader)
    if problems:
        (out_dir / PAK_NAME).unlink()
        raise SystemExit('Build failed verification, pak removed:\n  ' + '\n  '.join(problems[:50]))
    print(f'Wrote {out_dir / PAK_NAME} with {len(songs)} song(s): {", ".join(ids)} (verified)')


if __name__ == '__main__':
    sys.exit(main())
