"""Maestro custom songs.

  python maestro_mods.py build [audio files...]   copy any given files into songs/, build every song, install the pak
  python maestro_mods.py build --out DIR          write the pak to DIR instead of the game folder
  python maestro_mods.py templates                list base-game songs usable as "template"
  python maestro_mods.py ui                       song editor in the browser (listen, check and correct detection)

Options: --game PATH (Maestro install folder, auto-detected from Steam otherwise)
"""
import argparse, json, os, re, shutil, sys
from pathlib import Path

from kit import assets, pak, song as songlib, template
from kit.verify import verify

ROOT = Path(__file__).resolve().parent
SONGS, BUILD = ROOT / 'songs', ROOT / 'build'
PAK_NAME = 'MaestroCustomSongs_P.pak'  # _P = patch priority, loaded on top of the base game
GAME_PAK = 'WindowsNoEditor/Maestro/Content/Paks/pakchunk0-WindowsNoEditor.pak'


def find_game(arg):
    candidates = [Path(arg), Path(arg).parent] if arg else []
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


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    except json.JSONDecodeError as ex:
        raise SystemExit(f'{path}: invalid JSON ({ex})')


def discover():
    """Songs = audio files in songs/ (optional <name>.json next to them) or folders with one audio file / song.json."""
    found = []
    for entry in sorted(SONGS.iterdir()):
        if entry.name.startswith('.'): continue
        if entry.is_dir():
            cfg = read_json(entry / 'song.json')
            files = [entry / cfg['audio']] if cfg.get('audio') else \
                [f for f in entry.iterdir() if f.suffix.lower() in songlib.AUDIO_EXT]
            if len(files) == 1: found.append((files[0], cfg, entry, True))
            elif files or cfg: print(f'! {entry.name}: expected exactly one audio file (or "audio" in song.json), skipped')
        elif entry.suffix.lower() in songlib.AUDIO_EXT:
            found.append((entry, read_json(entry.with_suffix('.json')), SONGS, False))
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['build', 'templates', 'ui'])
    ap.add_argument('files', nargs='*', help='audio files to add to songs/ before building')
    ap.add_argument('--game')
    ap.add_argument('--out')
    a = ap.parse_args()
    if a.command == 'ui':
        from kit import chart, ui
        SONGS.mkdir(exist_ok=True)
        return ui.serve(ROOT, discover, songlib.make_song, chart.FAMILIES, list(template.TEMPLATE_CUES))
    game = find_game(a.game)
    reader = pak.PakReader(game / GAME_PAK)

    if a.command == 'templates':
        for k in sorted(reader.files):
            m = re.fullmatch(r'Maestro/Content/Scores/([^/]+)/DA_Track_\1\.uasset', k)
            if m: print(m.group(1))
        return

    SONGS.mkdir(exist_ok=True)
    for f in map(Path, a.files):
        if f.suffix.lower() not in songlib.AUDIO_EXT: raise SystemExit(f'{f}: not an audio file')
        if not (SONGS / f.name).exists(): shutil.copy2(f, SONGS / f.name); print(f'added {f.name}')

    songs, failed = [], []
    for audio_path, cfg, base, own_folder in discover():
        if cfg.get('enabled') is False:  # switched off in the editor / json: stays in songs/, not in the game
            print(f'- {audio_path.name}: disabled, not built')
            continue
        try:
            songs.append(songlib.make_song(audio_path, cfg, base, own_folder))
        except SystemExit as ex:
            failed.append(f'{audio_path.name}: {ex}')
    ids = [s['id'] for s in songs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes: raise SystemExit(f'Several songs share the id {", ".join(dupes)}: set a different "id" in their json')

    files, built = {}, []
    for s in songs:
        try:
            files.update(songlib.build_song(reader, s, BUILD / s['id']))
            built.append(s['id'])
        except SystemExit as ex:  # one broken song must not stop the others
            failed.append(f'{s["audio"].name}: {ex}')
    for f in failed: print('! skipped', f)
    out_dir = Path(a.out) if a.out else game / 'WindowsNoEditor/Maestro/Content/Paks/~mods'
    if not built and not failed:  # every song disabled (or none): take the mod out of the game
        if (out_dir / PAK_NAME).exists():
            (out_dir / PAK_NAME).unlink()
            return print(f'No songs enabled: removed {out_dir / PAK_NAME}, the game is back to its own songs.')
    if not built: raise SystemExit('No songs built. Put .flac/.mp3/... files into songs/ and run build again.')
    files.update(assets.track_list_override(reader, built))

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / (PAK_NAME + '.tmp')
    pak.write_pak(str(tmp), files)
    problems = verify(str(tmp), reader)
    if problems:
        tmp.unlink()
        raise SystemExit('Build failed verification, nothing installed:\n  ' + '\n  '.join(problems[:50]))
    try:
        os.replace(tmp, out_dir / PAK_NAME)
    except PermissionError:
        raise SystemExit(f'Cannot replace {out_dir / PAK_NAME}: close Maestro and build again.')
    print(f'Installed {out_dir / PAK_NAME}: {len(built)} song(s): {", ".join(built)}')


if __name__ == '__main__':
    sys.exit(main())
